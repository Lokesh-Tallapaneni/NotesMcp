"""Automation templates: sandboxed Jinja over an event's values, with limits and secret markers.

A person writes these (and an agent may draft them), so they run in Jinja's immutable sandbox,
see only plain data, and are held to size and time limits. A missing field renders as empty, as
Jira's smart values do. ``{{ secrets.name }}`` renders as a marker, never the value: a request is
rendered when its run is queued and stored that way, and the real value goes in only when it is
sent, so a run, a preview or a log never holds a secret.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from typing import Any, Final
from zoneinfo import ZoneInfo

from jinja2 import ChainableUndefined, TemplateError, TemplateSyntaxError
from jinja2.exceptions import SecurityError
from jinja2.sandbox import ImmutableSandboxedEnvironment

from notesmcp.core.errors import ValidationError

MAX_TEMPLATE_CHARS: Final[int] = 8_000
MAX_OUTPUT_CHARS: Final[int] = 64_000
# range() in a template gives at most this many numbers.
MAX_RANGE: Final[int] = 1_000
# A template's whole render, however it loops (a backstop: output and range are capped first).
RENDER_SECONDS: Final[float] = 2.0
_SECRET_MARK: Final[str] = "__NOTESMCP_SECRET_{}__"
_SECRET_FOUND: Final = re.compile(r"__NOTESMCP_SECRET_([A-Za-z0-9_]{1,40})__")
SECRET_NAME: Final = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
# Characters Telegram's MarkdownV2 needs escaped.
_MARKDOWN_V2: Final = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")
_LINK: Final = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_EMPHASIS: Final = re.compile(r"(\*\*|__|\*|_|~~|`)(.+?)\1")
_HEADING: Final = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)


class _Secrets(Mapping[str, str]):
    """``secrets.name`` as a marker; a name the channel does not keep is an error."""

    def __init__(self, names: Iterable[str]) -> None:
        self._names = frozenset(names)

    def __getitem__(self, name: str) -> str:
        if name not in self._names:
            raise SecurityError(f"no secret named {name!r} on this channel")
        return _SECRET_MARK.format(name)

    def __getattr__(self, name: str) -> str:
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]

    def __iter__(self) -> Any:
        return iter(sorted(self._names))

    def __len__(self) -> int:
        return len(self._names)


class _Sandbox(ImmutableSandboxedEnvironment):
    """The immutable sandbox, with ``*`` and ``**`` kept from building huge values."""

    intercepted_binops = frozenset({"*", "**"})

    def unsafe_undefined(self, obj: Any, attribute: str) -> Any:
        # Loud, not an empty string: a blocked reach is a mistake the editor should name.
        raise SecurityError(f"{attribute!r} of a {type(obj).__name__} is not available here")

    def call_binop(self, context: Any, operator: str, left: Any, right: Any) -> Any:
        if operator == "**" and isinstance(right, int) and abs(right) > 100:
            raise SecurityError("an exponent over 100 is not allowed in a template")
        if operator == "*":
            size = next((len(v) for v in (left, right) if isinstance(v, str | list | tuple)), 0)
            count = next((v for v in (left, right) if isinstance(v, int)), 1)
            if size * count > MAX_OUTPUT_CHARS:
                raise SecurityError("that repeat is longer than a template may produce")
        return super().call_binop(context, operator, left, right)


def _capped_range(*args: int) -> range:
    numbers = range(*args)
    if len(numbers) > MAX_RANGE:
        raise SecurityError(f"range() gives at most {MAX_RANGE} numbers in a template")
    return numbers


def _parse(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def _markdown_to_text(value: Any) -> str:
    text = _LINK.sub(r"\1", str(value or ""))
    text = _HEADING.sub("", text)
    previous = None
    while previous != text:
        previous, text = text, _EMPHASIS.sub(r"\2", text)
    return text


def _ago(value: Any, now: datetime) -> str:
    when = _parse(value)
    if when is None:
        return ""
    seconds = int((now - when).total_seconds())
    future, seconds = seconds < 0, abs(seconds)
    for size, unit in ((86_400, "day"), (3_600, "hour"), (60, "minute")):
        if seconds >= size:
            n = seconds // size
            words = f"{n} {unit}{'' if n == 1 else 's'}"
            return f"in {words}" if future else f"{words} ago"
    return "just now"


def _environment(zone: ZoneInfo, now: Callable[[], datetime]) -> _Sandbox:
    env = _Sandbox(
        autoescape=False,
        undefined=ChainableUndefined,
        finalize=lambda value: "" if value is None else value,
        keep_trailing_newline=True,
    )

    def date(value: Any, fmt: str = "%a %d %b %H:%M") -> str:
        when = _parse(value)
        if when is None:
            return ""
        return (when.astimezone(zone) if when.tzinfo else when).strftime(fmt)

    env.filters.update(
        date=date,
        ago=lambda value: _ago(value, now()),
        markdown_to_text=_markdown_to_text,
        escape_markdown=lambda value: _MARKDOWN_V2.sub(r"\\\1", str(value or "")),
        escape_html=lambda value: str(env.filters["escape"](value)),
    )
    env.globals = {"range": _capped_range, "dict": dict, "true": True, "false": False}
    return env


class TemplateEngine:
    """Templates rendered in one server zone; one engine per zone and clock."""

    def __init__(self, zone: ZoneInfo, now: Callable[[], datetime]) -> None:
        self._env = _environment(zone, now)

    def check(self, text: str, *, field: str) -> None:
        """Refuse ``text`` that is too long or not valid Jinja, naming ``field``."""
        if len(text) > MAX_TEMPLATE_CHARS:
            raise ValidationError(field=field, reason=f"at most {MAX_TEMPLATE_CHARS} characters")
        try:
            self._env.parse(text)
        except TemplateSyntaxError as exc:
            raise ValidationError(field=field, reason=f"line {exc.lineno}: {exc.message}") from exc

    def check_expression(self, text: str, *, field: str) -> None:
        try:
            self._env.compile_expression(text)
        except TemplateSyntaxError as exc:
            raise ValidationError(field=field, reason=str(exc.message)) from exc

    def render_now(
        self, text: str, context: Mapping[str, Any], *, secrets: Iterable[str] = (), field: str
    ) -> str:
        """``text`` over ``context`` on this thread; a failure is a ValidationError on ``field``.
        Output stops at MAX_OUTPUT_CHARS while it is produced, so a runaway template never holds
        more than that in memory."""
        self.check(text, field=field)
        values = {**context, "secrets": _Secrets(secrets)}
        parts: list[str] = []
        size = 0
        try:
            for part in self._env.from_string(text).generate(values):
                size += len(part)
                if size > MAX_OUTPUT_CHARS:
                    raise ValidationError(
                        field=field, reason=f"renders past {MAX_OUTPUT_CHARS} characters"
                    )
                parts.append(part)
        except SecurityError as exc:
            raise ValidationError(field=field, reason=str(exc)) from exc
        except TemplateError as exc:
            raise ValidationError(field=field, reason=str(exc)) from exc
        except (TypeError, ValueError, ArithmeticError, LookupError) as exc:
            raise ValidationError(field=field, reason=f"{type(exc).__name__}: {exc}") from exc
        return "".join(parts)

    async def render(
        self, text: str, context: Mapping[str, Any], *, secrets: Iterable[str] = (), field: str
    ) -> str:
        """As :meth:`render_now`, off the event loop and within RENDER_SECONDS."""
        names = tuple(secrets)
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.render_now, text, context, secrets=names, field=field),
                RENDER_SECONDS,
            )
        except TimeoutError as exc:
            raise ValidationError(
                field=field, reason=f"took over {RENDER_SECONDS:.0f} seconds to render"
            ) from exc

    def matches(self, expression: str, context: Mapping[str, Any], *, field: str) -> bool:
        """Whether the condition ``expression`` is true for ``context``."""
        try:
            return bool(self._env.compile_expression(expression)(**context))
        except (TemplateError, SecurityError, TypeError, ValueError, LookupError) as exc:
            raise ValidationError(field=field, reason=str(exc)) from exc


def secrets_named(text: str) -> list[str]:
    """The secret names a rendered request refers to."""
    return list(dict.fromkeys(_SECRET_FOUND.findall(text)))


def fill_secrets(text: str, values: Mapping[str, str], *, json_string: bool = False) -> str:
    """Put each secret's value where its marker is; ``json_string`` escapes it for a JSON string.
    A marker with no value left (a secret since removed) stays a ValidationError."""

    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise ValidationError(field="secrets", reason=f"the secret {name!r} is not set")
        found = values[name]
        return json.dumps(found)[1:-1] if json_string else found

    return _SECRET_FOUND.sub(value, text)


def mask_secrets(text: str) -> str:
    """A rendered request as a preview shows it: each secret as ``{{ secrets.name }}``."""
    return _SECRET_FOUND.sub(lambda m: "{{ secrets." + m.group(1) + " }}", text)


__all__ = [
    "MAX_OUTPUT_CHARS",
    "MAX_TEMPLATE_CHARS",
    "SECRET_NAME",
    "TemplateEngine",
    "fill_secrets",
    "mask_secrets",
    "secrets_named",
]
