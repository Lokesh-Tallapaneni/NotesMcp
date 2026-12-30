"""Automation templates: sandboxed Jinja over an event's values, with limits and secret markers.

A person writes these (and an agent may draft them), so they run in Jinja's immutable sandbox,
see only plain data, and are held to a budget per render: steps (each loop turn, call, operator
and filter), the size of any one value, the characters produced in all, and a deadline. Every
``for`` loop and every ``~`` join is routed through a guard when the template is compiled, and
the amplifying operations (padding, format widths, replace, join, repeats, big integers) are
checked before they allocate, so the thread doing the render stops itself; ``asyncio.wait_for``
alone cannot stop a thread. A missing field renders as empty, as Jira's smart values do.

``{{ secrets.name }}`` renders as a marker, never the value. The marker carries a random mark
made for that one render and stored with the request, so text in an item or a template cannot
spell a marker that is later filled in; the real value goes in only when the request is sent,
and a run, a preview or a log never holds a secret.
"""

from __future__ import annotations

import asyncio
import functools
import json
import re
import secrets as _random
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from jinja2 import (
    ChainableUndefined,
    TemplateError,
    TemplateSyntaxError,
    meta,
    nodes,
    pass_eval_context,
)
from jinja2.exceptions import SecurityError
from jinja2.filters import do_indent, do_join, do_replace
from jinja2.sandbox import ImmutableSandboxedEnvironment

from notesmcp.core.errors import ValidationError

MAX_TEMPLATE_CHARS: Final[int] = 8_000
MAX_OUTPUT_CHARS: Final[int] = 64_000
# range() in a template gives at most this many numbers.
MAX_RANGE: Final[int] = 1_000
# A template's whole render, however it loops.
RENDER_SECONDS: Final[float] = 2.0
# A condition is one expression per event: a much smaller budget.
EXPRESSION_SECONDS: Final[float] = 0.25
MAX_STEPS: Final[int] = 200_000
MAX_EXPRESSION_STEPS: Final[int] = 20_000
# The largest value one operation may build (characters, or the characters inside a list).
MAX_VALUE: Final[int] = 1_000_000
# Characters all operations of one render may build together.
MAX_PRODUCED: Final[int] = 8_000_000
MAX_WIDTH: Final[int] = 1_000
MAX_INT_BITS: Final[int] = 4_096
SECRET_NAME: Final = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_MARK: Final = re.compile(r"^[0-9a-f]{16}$")
# A ``%`` conversion's flags, width and precision, matched where a conversion starts.
_PERCENT_SPEC: Final = re.compile(r"[-#0 +]*(\*|\d+)?(?:\.(\*|\d+))?")
_BRACE_SPEC: Final = re.compile(r"\{[^{}]*:([^{}]*)\}")
_DIGITS: Final = re.compile(r"\d+")
# Characters Telegram's MarkdownV2 needs escaped.
_MARKDOWN_V2: Final = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")
# Bounded spans and no line breaks keep these linear on a long body (no backtracking blow-up).
_LINK: Final = re.compile(r"!?\[([^\]\n]{0,500})\]\([^)\n]{0,2000}\)")
_EMPHASIS: Final = re.compile(r"(\*\*|__|\*|_|~~|`)([^\n]{1,500}?)\1")
_EMPHASIS_PASSES: Final[int] = 4
_HEADING: Final = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)


@dataclass(slots=True)
class _Budget:
    """What one render or one condition may still spend."""

    deadline: float
    max_steps: int
    steps: int = 0
    produced: int = 0


_BUDGET: ContextVar[_Budget | None] = ContextVar("automation_template_budget", default=None)


def _tick(n: int = 1) -> None:
    budget = _BUDGET.get()
    if budget is None:
        return
    budget.steps += n
    if budget.steps > budget.max_steps:
        raise SecurityError(f"took over {budget.max_steps:,} steps")
    if budget.steps % 64 < n and time.monotonic() > budget.deadline:
        raise SecurityError("took too long")


def _weight(value: Any, limit: int = MAX_VALUE) -> int:
    """About how many characters ``value`` holds, counted only up to past ``limit``."""
    if isinstance(value, str | bytes):
        return len(value)
    if isinstance(value, Mapping):
        value = [*value.keys(), *value.values()]
    if isinstance(value, list | tuple | set | frozenset):
        total = len(value)
        for item in value:
            if total > limit:
                break
            total += _weight(item, limit - total)
        return total
    return 1


def _check_int(value: Any) -> None:
    is_int = isinstance(value, int) and not isinstance(value, bool)
    if is_int and value.bit_length() > MAX_INT_BITS:
        raise SecurityError(f"a number over {MAX_INT_BITS} bits is not allowed in a template")


def _account(value: Any) -> Any:
    """Count a value an operation built against the budget; refuse one that is too big."""
    _check_int(value)
    size = _weight(value)
    if size > MAX_VALUE:
        raise SecurityError(f"a value past {MAX_VALUE:,} characters is not allowed in a template")
    budget = _BUDGET.get()
    if budget is not None:
        budget.produced += size
        if budget.produced > MAX_PRODUCED:
            raise SecurityError(f"built over {MAX_PRODUCED:,} characters")
    return value


def _check_size(size: int) -> None:
    if size > MAX_VALUE:
        raise SecurityError(f"a value past {MAX_VALUE:,} characters is not allowed in a template")


def _check_width(width: Any) -> None:
    if isinstance(width, int) and width > MAX_WIDTH:
        raise SecurityError(f"a width over {MAX_WIDTH} is not allowed in a template")


def _check_percent(fmt: str) -> None:
    """``"%999999999d" % 1`` and ``"%(v)999999999s"`` build huge strings: refuse widths over
    MAX_WIDTH and ``*``. One pass over ``fmt``, so a long hostile format costs only its length."""
    at = fmt.find("%")
    while at != -1:
        start = at + 1
        if fmt.startswith("%", start):
            at = fmt.find("%", start + 1)
            continue
        if fmt.startswith("(", start):
            close = fmt.find(")", start)
            if close == -1:
                return  # an unclosed key: Python refuses it before building anything
            if "(" in fmt[start + 1 : close]:
                raise SecurityError("a nested key is not allowed in a template's % format")
            start = close + 1
        spec = _PERCENT_SPEC.match(fmt, start)
        if spec is not None:
            for part in spec.groups():
                if part == "*":
                    raise SecurityError("a width from the arguments is not allowed in a template")
                if part:
                    _check_width(int(part))
        at = fmt.find("%", start)


def _check_braces(fmt: str) -> None:
    """``"{:>999999999}".format(1)`` and nested ``{:{w}}`` widths, refused before formatting."""
    for spec in _BRACE_SPEC.findall(fmt):
        for digits in _DIGITS.findall(spec):
            _check_width(int(digits))
    if re.search(r"\{[^{}]*:[^{}]*\{", fmt):
        raise SecurityError("a width from the arguments is not allowed in a template")


def _replaced_size(text: str, old: str, new: str, count: int | None) -> int:
    hits = len(text) + 1 if old == "" else text.count(old)
    if count is not None and count >= 0:
        hits = min(hits, count)
    return len(text) + hits * (len(new) - len(old))


def _guard_iter(iterable: Any) -> Iterator[Any]:
    """Every ``for`` loop runs through this: each turn is a step."""
    for value in iterable:
        _tick()
        yield value


def _guard_concat(*parts: Any) -> str:
    """Every ``~`` join runs through this."""
    texts = [str(part) for part in parts]
    _check_size(sum(len(t) for t in texts))
    return str(_account("".join(texts)))


def _guarded_join(parts: Iterable[Any]) -> str:
    """The sandbox's ``concat``: block ``set``, macros and ``filter`` blocks build through it."""
    texts = [str(part) for part in parts]
    _check_size(sum(len(t) for t in texts))
    return str(_account("".join(texts)))


def _guard_tree(tree: nodes.Template, env: Any) -> None:
    def call(name: str, args: list[nodes.Expr], lineno: int) -> nodes.Call:
        node = nodes.Call(nodes.Name(name, "load", lineno=lineno), args, [], None, None,
                          lineno=lineno)  # fmt: skip
        node.set_environment(env)
        return node

    for loop in list(tree.find_all(nodes.For)):
        loop.iter = call("_nm_iter", [cast(nodes.Expr, loop.iter)], loop.lineno)
    for concat in list(tree.find_all(nodes.Concat)):
        concat.nodes = [call("_nm_concat", list(concat.nodes), concat.lineno)]


def _str_method(text: str, name: str, method: Callable[..., Any]) -> Callable[..., Any]:
    """A string method a template may call, with its amplifying arguments checked first."""

    def guarded(*args: Any, **kwargs: Any) -> Any:
        if name in {"ljust", "rjust", "center", "zfill"} and args:
            _check_width(args[0])
        elif name == "expandtabs":
            _check_size(len(text) * int(args[0] if args else kwargs.get("tabsize", 8)))
        elif name == "replace" and len(args) >= 2:
            count = args[2] if len(args) > 2 else kwargs.get("count")
            _check_size(_replaced_size(text, str(args[0]), str(args[1]),
                                       count if isinstance(count, int) else None))  # fmt: skip
        elif name == "join" and args:
            items = [str(v) for v in _guard_iter(args[0])]
            _check_size(sum(len(v) for v in items) + len(text) * len(items))
            args = (items, *args[1:])
        return method(*args, **kwargs)

    return guarded


_GUARDED_STR_METHODS: Final = frozenset(
    {"ljust", "rjust", "center", "zfill", "expandtabs", "replace", "join"}
)


@pass_eval_context
def _replace_filter(eval_ctx: Any, s: Any, old: Any, new: Any, count: int | None = None) -> str:
    _check_size(_replaced_size(str(s), str(old), str(new), count))
    return do_replace(eval_ctx, s, old, new, count)


@pass_eval_context
def _join_filter(eval_ctx: Any, value: Any, d: str = "", attribute: Any = None) -> str:
    items = list(_guard_iter(value))
    texts = [str(v) for v in items] if attribute is None else None
    if texts is not None:
        _check_size(sum(len(t) for t in texts) + len(str(d)) * len(texts))
    return str(do_join(eval_ctx, items, d, attribute))


def _indent_filter(s: Any, width: int | str = 4, first: bool = False, blank: bool = False) -> str:
    text = str(s)
    pad = width if isinstance(width, int) else len(str(width))
    _check_size(len(text) + (text.count("\n") + 1) * max(pad, 0))
    return do_indent(text, width, first, blank)


def _center_filter(value: Any, width: int = 80) -> str:
    _check_width(width)
    return str(value).center(width)


def _format_filter(value: Any, *args: Any, **kwargs: Any) -> str:
    text = str(value)
    _check_percent(text)
    if args and kwargs:
        raise SecurityError("give format() either positions or names, not both")
    return text % (kwargs or args)


def _guard_filter(name: str, func: Callable[..., Any]) -> Callable[..., Any]:
    """Each filter call is a step, and what it returns is counted against the budget."""

    @functools.wraps(func)
    def guarded(*args: Any, **kwargs: Any) -> Any:
        _tick()
        result = func(*args, **kwargs)
        return result if isinstance(result, Iterator) else _account(result)

    return guarded


class _Secrets(Mapping[str, str]):
    """``secrets.name`` as a marker; a name the channel does not keep is an error."""

    def __init__(self, names: Iterable[str], mark: str) -> None:
        self._names = frozenset(names)
        self._mark = mark

    def __getitem__(self, name: str) -> str:
        if name not in self._names:
            raise SecurityError(f"no secret named {name!r} on this channel")
        return secret_marker(self._mark, name)

    def __getattr__(self, name: str) -> str:
        if name.startswith("_"):
            raise AttributeError(name)
        return self[name]

    def __iter__(self) -> Any:
        return iter(sorted(self._names))

    def __len__(self) -> int:
        return len(self._names)


class _Sandbox(ImmutableSandboxedEnvironment):
    """The immutable sandbox with every step, value and amplifier held to the render's budget."""

    intercepted_binops = frozenset({"+", "-", "*", "/", "//", "%", "**"})
    # Block set, macros and filter blocks join their output through this.
    concat = staticmethod(_guarded_join)

    def _generate(
        self, source: nodes.Template, name: str | None, filename: str | None,
        defer_init: bool = False,
    ) -> str:  # fmt: skip
        _guard_tree(source, self)
        return super()._generate(source, name, filename, defer_init)

    def unsafe_undefined(self, obj: Any, attribute: str) -> Any:
        # Loud, not an empty string: a blocked reach is a mistake the editor should name.
        raise SecurityError(f"{attribute!r} of a {type(obj).__name__} is not available here")

    def getitem(self, obj: Any, argument: Any) -> Any:
        # ``'x'['ljust']`` reaches a method by subscript: it gets the same guards as a dot.
        if isinstance(obj, str) and isinstance(argument, str):
            return self.getattr(obj, argument)
        return super().getitem(obj, argument)

    def getattr(self, obj: Any, attribute: str) -> Any:
        if isinstance(obj, str):
            if attribute in {"format", "format_map"}:
                _check_braces(obj)
            elif attribute in _GUARDED_STR_METHODS:
                return _str_method(obj, attribute, getattr(obj, attribute))
        return super().getattr(obj, attribute)

    def call(__self, __context: Any, __obj: Any, *args: Any, **kwargs: Any) -> Any:
        _tick()
        return _account(super().call(__context, __obj, *args, **kwargs))

    def call_binop(self, context: Any, operator: str, left: Any, right: Any) -> Any:
        _tick()
        if operator == "**":
            if isinstance(right, int) and abs(right) > 100:
                raise SecurityError("an exponent over 100 is not allowed in a template")
            both = isinstance(left, int) and isinstance(right, int) and right > 0
            if both and left.bit_length() * right > MAX_INT_BITS:
                raise SecurityError(f"a number over {MAX_INT_BITS} bits is not allowed")
        elif operator == "*":
            ints = [v for v in (left, right) if isinstance(v, int) and not isinstance(v, bool)]
            if len(ints) == 2 and ints[0].bit_length() + ints[1].bit_length() > MAX_INT_BITS:
                raise SecurityError(f"a number over {MAX_INT_BITS} bits is not allowed")
            other = next((v for v in (left, right) if not isinstance(v, int)), None)
            if other is not None and ints:
                _check_size(_weight(other) * max(ints[0], 0))
        elif operator == "+":
            if not isinstance(left, int | float) or not isinstance(right, int | float):
                _check_size(_weight(left) + _weight(right))
        elif operator == "%" and isinstance(left, str):
            _check_percent(left)
        return _account(super().call_binop(context, operator, left, right))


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
    for _ in range(_EMPHASIS_PASSES):  # nested emphasis, a few levels deep
        stripped = _EMPHASIS.sub(r"\2", text)
        if stripped == text:
            break
        text = stripped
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
        try:
            return (when.astimezone(zone) if when.tzinfo else when).strftime(fmt)
        except OverflowError:  # the last or first day of the calendar has no day in this zone
            return str(value)

    escape = env.filters["escape"]
    env.filters.update(
        date=date,
        ago=lambda value: _ago(value, now()),
        markdown_to_text=_markdown_to_text,
        escape_markdown=lambda value: _MARKDOWN_V2.sub(r"\\\1", str(value or "")),
        escape_html=lambda value: str(escape(value)),
        replace=_replace_filter,
        join=_join_filter,
        indent=_indent_filter,
        center=_center_filter,
        format=_format_filter,
    )
    env.filters = {name: _guard_filter(name, f) for name, f in env.filters.items()}
    env.globals = {
        "range": _capped_range,
        "dict": dict,
        "true": True,
        "false": False,
        "_nm_iter": _guard_iter,
        "_nm_concat": _guard_concat,
    }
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

    def names_used(self, text: str) -> set[str]:
        """The top-level names a (valid) template reads, such as ``item`` or ``secrets``."""
        return set(meta.find_undeclared_variables(self._env.parse(text)))

    def check_expression(self, text: str, *, field: str) -> None:
        if len(text) > MAX_TEMPLATE_CHARS:
            raise ValidationError(field=field, reason=f"at most {MAX_TEMPLATE_CHARS} characters")
        try:
            self._env.compile_expression(text)
        except TemplateSyntaxError as exc:
            raise ValidationError(field=field, reason=str(exc.message)) from exc

    def render_now(
        self,
        text: str,
        context: Mapping[str, Any],
        *,
        secrets: Iterable[str] = (),
        mark: str = "",
        field: str,
    ) -> str:
        """``text`` over ``context`` on this thread, within its budget; a failure is a
        ValidationError on ``field``. ``secrets`` render as markers carrying ``mark``."""
        self.check(text, field=field)
        names = tuple(secrets)
        if names and not _MARK.match(mark):
            raise ValueError("secret markers need a mark from new_mark()")
        values = {**context, "secrets": _Secrets(names, mark)}
        parts: list[str] = []
        size = 0
        budget = _Budget(deadline=time.monotonic() + RENDER_SECONDS, max_steps=MAX_STEPS)
        token = _BUDGET.set(budget)
        try:
            for part in self._env.from_string(text).generate(values):
                size += len(part)
                if size > MAX_OUTPUT_CHARS:
                    raise ValidationError(
                        field=field, reason=f"renders past {MAX_OUTPUT_CHARS} characters"
                    )
                parts.append(part)
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError(field=field, reason=_failure(exc)) from exc
        finally:
            _BUDGET.reset(token)
        return "".join(parts)

    async def render(
        self,
        text: str,
        context: Mapping[str, Any],
        *,
        secrets: Iterable[str] = (),
        mark: str = "",
        field: str,
    ) -> str:
        """As :meth:`render_now`, off the event loop. The budget stops the thread itself; the
        wait here is only a backstop for a step the budget cannot see."""
        render = functools.partial(
            self.render_now, text, context, secrets=tuple(secrets), mark=mark, field=field
        )
        try:
            async with asyncio.timeout(RENDER_SECONDS + 1):
                return await asyncio.to_thread(render)
        except TimeoutError as exc:
            raise ValidationError(
                field=field, reason=f"took over {RENDER_SECONDS:.0f} seconds to render"
            ) from exc

    def matches_now(self, expression: str, context: Mapping[str, Any], *, field: str) -> bool:
        """Whether the condition ``expression`` is true for ``context``, on this thread and within
        the small budget of one condition; any failure is a ValidationError on ``field``."""
        budget = _Budget(deadline=time.monotonic() + EXPRESSION_SECONDS,
                         max_steps=MAX_EXPRESSION_STEPS)  # fmt: skip
        token = _BUDGET.set(budget)
        try:
            return bool(self._env.compile_expression(expression)(**context))
        except Exception as exc:
            raise ValidationError(field=field, reason=_failure(exc)) from exc
        finally:
            _BUDGET.reset(token)


def _failure(exc: Exception) -> str:
    if isinstance(exc, SecurityError | TemplateError):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


def new_mark() -> str:
    """A fresh mark for one rendered request's secret markers."""
    return _random.token_hex(8)


def secret_marker(mark: str, name: str) -> str:
    return f"__NOTESMCP_SECRET_{mark}_{name}__"


def _markers(mark: str) -> re.Pattern[str]:
    if not _MARK.match(mark):
        raise ValidationError(field="request", reason="the stored request has no secret mark")
    return re.compile(rf"__NOTESMCP_SECRET_{mark}_([a-z][a-z0-9_]{{0,39}})__")


def fill_secrets(
    text: str, values: Mapping[str, str], *, mark: str, json_string: bool = False
) -> str:
    """Put each secret's value where a marker with ``mark`` is (only those: a marker spelled by
    hand has no mark and stays text); ``json_string`` escapes it for a JSON string. A marker whose
    secret was removed since is a ValidationError."""

    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise ValidationError(field="secrets", reason=f"the secret {name!r} is not set")
        found = values[name]
        return json.dumps(found)[1:-1] if json_string else found

    return _markers(mark).sub(value, text)


def mask_secrets(text: str, *, mark: str) -> str:
    """A rendered request as a preview shows it: each secret as ``{{ secrets.name }}``."""
    return _markers(mark).sub(lambda m: "{{ secrets." + m.group(1) + " }}", text)


__all__ = [
    "MAX_OUTPUT_CHARS",
    "MAX_TEMPLATE_CHARS",
    "SECRET_NAME",
    "TemplateEngine",
    "fill_secrets",
    "mask_secrets",
    "new_mark",
    "secret_marker",
]
