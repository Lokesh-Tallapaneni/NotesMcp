"""Automation channels: where messages go, set up once by a person and used by many automations.

A channel is a request template (method, URL, headers, content type, body) plus secrets kept in
the credential store, never returned. Only a person's admin key creates or changes one: an agent
must never add a destination, since an enabled automation sends this server's data there.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Final, TypedDict
from urllib.parse import quote, quote_plus

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.event_context import blank_item, server_url
from notesmcp.aggregator.outbound_webhooks import (
    EXCERPT_CHARS,
    SendResult,
    send_request,
    signature,
)
from notesmcp.aggregator.record_values import blank_record
from notesmcp.cache.automations import StoredChannel
from notesmcp.core.automation_events import TemplateValues
from notesmcp.core.errors import NotFoundError, StaleWriteError, ValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.core.ulid import new_ulid
from notesmcp.security.public_url import (
    NOT_PUBLIC,
    check_url,
    is_on_local_network,
    resolve_addresses,
    resolve_public,
)
from notesmcp.security.scope import require_person
from notesmcp.services.automation_templates import (
    SECRET_NAME,
    TemplateEngine,
    fill_secrets,
    new_mark,
)

MAX_CHANNELS: Final[int] = 20
MAX_HEADERS: Final[int] = 10
SECRET_SOURCE_PREFIX: Final[str] = "automation-channel:"
SIGNING_SECRET: Final[str] = "signing_secret"
METHODS: Final[frozenset[str]] = frozenset({"POST", "PUT", "PATCH", "GET"})
CONTENT_TYPES: Final[tuple[str, ...]] = (
    "application/json",
    "text/plain",
    "application/x-www-form-urlencoded",
)
_HEADER_NAME: Final = re.compile(r"^[A-Za-z0-9-]{1,64}$")
# Headers a channel may not set: the sender owns them, and hop-by-hop ones would change how the
# request itself travels.
_RESERVED: Final = frozenset({
    "host", "content-length", "accept-encoding", "x-notesmcp-signature", "x-notesmcp-delivery",
    "user-agent", "transfer-encoding", "connection", "te", "trailer", "upgrade", "keep-alive",
    "proxy-authorization", "proxy-connection",
})  # fmt: skip
# A secret this long (or any that is not just digits) is hidden wherever it appears; a shorter
# number only as a whole number. The start of a secret cut off where a reply was clipped is
# hidden from this many characters on.
_SCRUB_ANYWHERE: Final[int] = 8
_FRAGMENT: Final[int] = 4
_TLS_REASON: Final[str] = (
    "use an https address: this channel sends secrets, and plain http would show them to "
    "anyone on the way"
)
_PRIVATE_HINT: Final[str] = (
    "That address is on this computer or its network. To send to a receiver you run yourself, "
    "start NotesMCP with NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1."
)


class RenderedRequest(TypedDict):
    """A channel's request as a run stores it: secrets are markers carrying ``mark``."""

    method: str
    url: str
    headers: dict[str, str]
    content_type: str
    body: str
    mark: str
    # The channel's request template this was rendered from (see channel_digest).
    channel: str


@dataclass(frozen=True, slots=True)
class Preset:
    name: str
    label: str
    method: str
    url: str
    content_type: str
    body: str
    secrets: tuple[str, ...]
    headers: tuple[tuple[str, str], ...] = ()
    hint: str = ""


PRESETS: Final[tuple[Preset, ...]] = (
    Preset(
        "telegram", "Telegram", "POST",
        "https://api.telegram.org/bot{{ secrets.bot_token }}/sendMessage", "application/json",
        '{"chat_id": "{{ secrets.chat_id }}", "text": {{ message | tojson }}, '
        '"disable_web_page_preview": true}',
        ("bot_token", "chat_id"),
        hint="Make a bot with @BotFather for the token; message it, then read your chat id.",
    ),
    Preset(
        "slack", "Slack", "POST", "{{ secrets.webhook_url }}", "application/json",
        '{"text": {{ message | tojson }}}', ("webhook_url",),
        hint="An incoming webhook URL from your Slack app.",
    ),
    Preset(
        "discord", "Discord", "POST", "{{ secrets.webhook_url }}", "application/json",
        '{"content": {{ message | tojson }}}', ("webhook_url",),
        hint="Channel settings › Integrations › Webhooks › Copy URL.",  # noqa: RUF001
    ),
    Preset(
        "teams", "Microsoft Teams", "POST", "{{ secrets.webhook_url }}", "application/json",
        '{"text": {{ message | tojson }}}', ("webhook_url",),
        hint="An incoming webhook (or Workflows) URL for the channel.",
    ),
    Preset(
        "ntfy", "ntfy", "POST", "https://ntfy.sh/{{ secrets.topic }}", "text/plain",
        "{{ message }}", ("topic",), headers=(("Title", "{{ event.label }}"),),
        hint="Pick a hard-to-guess topic; change the address for your own ntfy server.",
    ),
    Preset(
        "generic", "Generic JSON", "POST", "https://example.com/notesmcp", "application/json",
        '{"event": {{ event | tojson }}, "item": {{ item | tojson }}, '
        '"record": {{ record | tojson }}, "who": {{ who | tojson }}, '
        '"message": {{ message | tojson }}}',
        (),
        hint="Your own receiver: the event as JSON, optionally signed like webhooks.",
    ),
)  # fmt: skip
_PRESETS: Final[dict[str, Preset]] = {p.name: p for p in PRESETS}


@dataclass(frozen=True, slots=True)
class ChannelView:
    """A channel as the page shows it: its templates and which secrets are set, never values."""

    id: str
    name: str
    preset: str
    method: str
    url: str
    headers: dict[str, str]
    content_type: str
    body: str
    sign: bool
    secrets: tuple[str, ...]
    enabled: bool
    disabled_reason: str | None
    consecutive_failures: int
    last_delivered_at: str | None
    automations: int
    # Send it back with an edit: a channel changed since answers 409.
    generation: int


def secret_source(channel_id: str) -> str:
    return f"{SECRET_SOURCE_PREFIX}{channel_id}"


def engine(agg: AggregatorService) -> TemplateEngine:
    return TemplateEngine(agg.local_day.zone, agg.local_day.now)


def _values(agg: AggregatorService, message: str, *, event: str, label: str,
            title: str) -> TemplateValues:  # fmt: skip
    base = server_url(agg.settings)
    now = agg.local_day.now().isoformat()
    return {
        "message": message,
        "event": {"name": event, "label": label, "at": now, "at_text": now[:16]},
        "who": {"name": "NotesMCP", "kind": "system"},
        # Every field a real item has, so a template valid for events is valid here too.
        "item": blank_item()
        | ({"title": title, "url": base, "kind": "task", "source": "local"} if title else {}),
        "record": blank_record(),
        "change": {"fields": [], "before": {}, "after": {}},
        "server": {"url": base},
    }


def sample_context(agg: AggregatorService, message: str) -> TemplateValues:
    """What a test or a preview renders a channel with when no real event is at hand."""
    return _values(agg, message, event="test", label="Test", title="A test from NotesMCP")


def sample_record_context(
    agg: AggregatorService, message: str, definition: RecordTypeDef | None
) -> TemplateValues:
    """A test event about a sample record of ``definition``, each field holding a value of its
    kind, so a template for record events is tried on values it will meet."""
    values = _values(agg, message, event="test", label="Test", title="")
    fields = {f.name: _sample_value(f) for f in definition.fields} if definition else {}
    values["record"] |= {
        "title": "A test from NotesMCP",
        "url": server_url(agg.settings),
        "type": definition.name if definition else "",
        "fields": fields,
    }
    return values


def _sample_value(field: FieldDef) -> Any:
    if field.kind is FieldKind.LIST or field.many:
        member = field.item
        return [_sample_value(member) if member is not None else "Sample"]
    if field.kind is FieldKind.OBJECT:
        return {f.name: _sample_value(f) for f in field.fields}
    if field.kind is FieldKind.ENUM:
        return field.options[0] if field.options else ""
    if field.kind is FieldKind.MONEY:
        return f"100.00 {field.currency or 'EUR'}"
    samples: dict[FieldKind, Any] = {
        FieldKind.NUMBER: 1, FieldKind.PERCENT: 0.25, FieldKind.BOOLEAN: True,
        FieldKind.DATE: "2026-01-31", FieldKind.DATETIME: "2026-01-31T09:00:00Z",
        FieldKind.URL: "https://example.com", FieldKind.EMAIL: "sam@example.com",
    }  # fmt: skip
    return samples.get(field.kind, "Sample")


def folded_context(agg: AggregatorService, message: str, count: int) -> TemplateValues:
    """What an "and N more" run renders a channel with: event ``folded``, no item or record."""
    return _values(agg, message, event="folded", label=f"…and {count} more", title="")


def channel_digest(channel: StoredChannel) -> str:
    """A digest of where and how the channel sends, its generation included (bumped by every
    save, a replaced secret too: a preset's whole address may be one). A run queued for another
    generation is not sent, and a send that read secrets across a save is refused."""
    parts = [channel.method, channel.url, channel.headers, channel.content_type, channel.body,
             list(channel.secret_names), channel.sign, channel.generation]  # fmt: skip
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


async def check_tls(agg: AggregatorService, channel: StoredChannel, url: str) -> bool:
    """A channel that carries secrets sends them over https. ``url`` is the address with its
    secrets filled in (a preset's whole address may be a secret). Plain http is allowed only to a
    receiver on this computer or its network, and only where the operator allows those; then the
    answer is True and the send must hold to it (``send_request(only_private=True)``), since the
    name may resolve differently by the time it is sent."""
    if not (channel.secret_names or channel.sign) or not url.strip().lower().startswith("http://"):
        return False
    if agg.settings.webhooks_allow_private:
        _, host, port = check_url(url)
        try:
            addresses = await resolve_addresses(host, port)
        except NotFoundError:
            return True  # the send itself reports an address that cannot be found
        # Every address, not just some: a send goes to the first, which may be the public one.
        if addresses and all(is_on_local_network(a) for a in addresses):
            return True  # a receiver on this computer or its network
    raise ValidationError(field="url", reason=_TLS_REASON)


def scrubbed(text: str | None, values: Mapping[str, str]) -> str | None:
    """A receiver's answer as it is stored and shown: a secret it echoed back is hidden, as sent
    raw, inside a JSON string or in a URL, a short one as a whole word, and the start of one cut
    off where the answer was clipped."""
    if not text:
        return text
    forms = {
        form
        for value in values.values()
        if value
        for form in (value, json.dumps(value)[1:-1], quote(value, safe=""), quote_plus(value))
    }
    for form in sorted(forms, key=len, reverse=True):
        if len(form) >= _SCRUB_ANYWHERE or not form.isdigit():
            text = text.replace(form, "[secret]")
        else:  # a short number ("4242") inside a longer one is not the secret: a whole number is
            text = re.sub(rf"(?<!\d){re.escape(form)}(?!\d)", "[secret]", text)
    if len(text) < EXCERPT_CHARS:
        return text  # not clipped: a reply that merely ends like a secret's start is left alone
    for form in forms:
        # Only prefixes no longer than the reply can end it.
        for cut in range(min(len(form) - 1, len(text)), _FRAGMENT - 1, -1):
            if text.endswith(form[:cut]):
                return text[: len(text) - cut] + "[secret]"
    return text


async def coherent_secrets(agg: AggregatorService, channel: StoredChannel) -> dict[str, str]:
    """The channel's secrets, read after ``channel`` was: when the channel's request changed in
    between (an edit saves the request and its secrets together), a new secret could otherwise be
    paired with the old address, so that is a ValidationError instead."""
    values = await secret_values(agg, channel)
    now = await agg.cache.automations.get_channel(channel.id)
    if now is None or channel_digest(now) != channel_digest(channel):
        raise ValidationError(field="channel", reason="the channel changed meanwhile; try again")
    return values


async def secret_values(agg: AggregatorService, channel: StoredChannel) -> dict[str, str]:
    """The channel's secrets, for a send only; a missing one is simply absent."""
    found: dict[str, str] = {}
    for name in (*channel.secret_names, *((SIGNING_SECRET,) if channel.sign else ())):
        value = await agg.credential_store.get(secret_source(channel.id), name)
        if value:
            found[name] = value
    return found


async def render_request(
    agg: AggregatorService, channel: StoredChannel, values: Mapping[str, Any]
) -> RenderedRequest:
    """The channel's request for ``values`` (which include ``message``), with secret markers
    carrying a mark made for this render: what a run stores and a preview shows."""
    eng = engine(agg)
    names = channel.secret_names
    mark = new_mark()
    headers = {
        name: await eng.render(text, values, secrets=names, mark=mark, field=f"headers.{name}")
        for name, text in channel.headers.items()
    }
    url = await eng.render(channel.url, values, secrets=names, mark=mark, field="url")
    body = await eng.render(channel.body, values, secrets=names, mark=mark, field="body")
    return RenderedRequest(method=channel.method, url=url.strip(), headers=headers,
                           content_type=channel.content_type, body=body, mark=mark,
                           channel=channel_digest(channel))  # fmt: skip


def built_request(
    request: Mapping[str, Any], values: Mapping[str, str], *, sign: bool
) -> tuple[str, str, dict[str, str], bytes]:
    """A stored request with its secrets put in, ready to send: method, URL, headers, body. Only
    markers with the request's own mark are filled, never one that arrived in an item's text."""
    json_body = request["content_type"] == "application/json"
    mark = str(request.get("mark") or "")
    url = fill_secrets(request["url"], values, mark=mark)
    headers = {k: fill_secrets(v, values, mark=mark) for k, v in request["headers"].items()}
    body = fill_secrets(request["body"], values, mark=mark, json_string=json_body).encode()
    if json_body and body.strip():
        try:
            json.loads(body)
        except ValueError as exc:
            raise ValidationError(
                field="body", reason=f"the body is not valid JSON after rendering ({exc})"
            ) from exc
    if any("\n" in v or "\r" in v for v in headers.values()):
        raise ValidationError(field="headers", reason="a header value cannot hold a line break")
    headers["Content-Type"] = str(request["content_type"])
    if sign and SIGNING_SECRET in values:
        headers["X-NotesMCP-Signature"] = signature(values[SIGNING_SECRET], body)
    return str(request["method"]), url, headers, body


async def _checked_url(agg: AggregatorService, url: str) -> None:
    _, host, port = check_url(url)
    try:
        await resolve_public(host, port, allow_private=agg.settings.webhooks_allow_private)
    except ValidationError as exc:
        reason = _PRIVATE_HINT if exc.reason == NOT_PUBLIC else exc.reason
        raise ValidationError(field="url", reason=reason) from exc
    except NotFoundError as exc:
        raise ValidationError(field="url", reason=f"{host} could not be found.") from exc


def _checked_headers(headers: Mapping[str, Any]) -> dict[str, str]:
    if len(headers) > MAX_HEADERS:
        raise ValidationError(field="headers", reason=f"at most {MAX_HEADERS} headers")
    out: dict[str, str] = {}
    for name, value in headers.items():
        if not isinstance(name, str) or not _HEADER_NAME.match(name):
            raise ValidationError(field="headers", reason=f"{name!r} is not a header name")
        if name.casefold() in _RESERVED or name.casefold() == "content-type":
            raise ValidationError(field=f"headers.{name}", reason="set by NotesMCP")
        if not isinstance(value, str):
            raise ValidationError(field=f"headers.{name}", reason="a text value")
        out[name] = value
    return out


async def _channel(agg: AggregatorService, channel_id: str) -> StoredChannel:
    found = await agg.cache.automations.get_channel(channel_id)
    if found is None:
        raise NotFoundError(f"channel {channel_id} not found")
    return found


async def _view(agg: AggregatorService, channel: StoredChannel) -> ChannelView:
    used = sum(
        1 for a in await agg.cache.automations.list_automations() if a.channel_id == channel.id
    )
    return ChannelView(
        id=channel.id,
        name=channel.name,
        preset=channel.preset,
        method=channel.method,
        url=channel.url,
        headers=channel.headers,
        content_type=channel.content_type,
        body=channel.body,
        sign=channel.sign,
        secrets=channel.secret_names,
        enabled=channel.enabled,
        disabled_reason=channel.disabled_reason,
        consecutive_failures=channel.consecutive_failures,
        last_delivered_at=channel.last_delivered_at,
        automations=used,
        generation=channel.generation,
    )


async def list_channels(agg: AggregatorService) -> list[ChannelView]:
    require_person("manage automation channels")
    return [await _view(agg, c) for c in await agg.cache.automations.list_channels()]


async def channel_names(agg: AggregatorService) -> list[dict[str, str]]:
    """The channels an automation can send to, by id and name only (an agent may read these)."""
    return [
        {"id": c.id, "name": c.name, "preset": c.preset}
        for c in await agg.cache.automations.list_channels()
    ]


async def save_channel(
    agg: AggregatorService,
    *,
    channel_id: str | None,
    name: str,
    preset: str,
    method: str | None = None,
    url: str | None = None,
    headers: Mapping[str, Any] | None = None,
    content_type: str | None = None,
    body: str | None = None,
    sign: bool | None = None,
    secret_values_given: Mapping[str, str | None] | None = None,
    generation: int | None = None,
) -> tuple[ChannelView, str | None]:
    """Create (``channel_id`` None) or replace a channel. Unset parts come from the preset for a
    new channel and stay as they are for an existing one.

    ``secret_values_given``: a value sets that secret, None removes it, and one not named keeps
    what is stored. ``generation`` is the one the editor loaded (the view's): a save over a channel
    changed since then is a 409, never a mix of the two edits. Answers the view and, when
    signing is first turned on, the signing secret
    (shown only now).
    """
    require_person("manage automation channels")
    template = _PRESETS.get(preset)
    if template is None:
        raise ValidationError(field="preset", reason=f"one of {sorted(_PRESETS)}")
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValidationError(field="name", reason="1 to 80 characters")
    old = await _channel(agg, channel_id) if channel_id else None
    method = (method or (old.method if old else template.method)).upper()
    if method not in METHODS:
        raise ValidationError(field="method", reason=f"one of {sorted(METHODS)}")
    content_type = content_type or (old.content_type if old else template.content_type)
    if content_type not in CONTENT_TYPES:
        raise ValidationError(field="content_type", reason=f"one of {list(CONTENT_TYPES)}")
    if headers is None:
        headers = old.headers if old else dict(template.headers)
    checked_headers = _checked_headers(headers)
    url = url if url is not None else (old.url if old else template.url)
    sign = sign if sign is not None else (old.sign if old else False)
    body = body if body is not None else (old.body if old else template.body)
    eng = engine(agg)
    eng.check(url, field="url")
    # The address may use only secrets and fixed text: built from an item's fields, whoever can
    # edit an item could choose where the channel's secrets are sent.
    unknown = sorted(eng.names_used(url) - {"secrets"})
    if unknown:
        raise ValidationError(
            field="url", reason=f"the address can use only secrets, not {unknown[0]}"
        )
    eng.check(body, field="body")
    for header, text in checked_headers.items():
        eng.check(text, field=f"headers.{header}")
    given = dict(secret_values_given or {})
    for key in given:
        if not SECRET_NAME.match(key) or key == SIGNING_SECRET:
            raise ValidationError(field=f"secrets.{key}", reason="a-z, 0-9 and _, 40 at most")
    kept = set(old.secret_names) if old else set()
    names = sorted(
        (kept | {k for k, v in given.items() if v}) - {k for k, v in given.items() if v is None}
    )
    # The templates may use only secrets the channel keeps.
    referenced = {m for text in (url, body, *checked_headers.values()) for m in _referenced(text)}
    missing = sorted(referenced - set(names))
    if missing:
        raise ValidationError(field=f"secrets.{missing[0]}", reason="used by the templates; set it")
    now = agg.clock().isoformat()
    channel = StoredChannel(
        id=old.id if old else new_ulid(),
        name=name,
        preset=preset,
        method=method,
        url=url,
        headers=checked_headers,
        content_type=content_type,
        body=body,
        sign=sign,
        secret_names=tuple(names),
        enabled=old.enabled if old else True,
        disabled_reason=old.disabled_reason if old else None,
        consecutive_failures=old.consecutive_failures if old else 0,
        last_delivered_at=old.last_delivered_at if old else None,
        created_at=old.created_at if old else now,
        updated_at=now,
    )
    # The address is checked with the real secrets put in, as a send would build it.
    stored = await secret_values(agg, channel) if old else {}
    values = {**stored, **{k: v for k, v in given.items() if v}}
    request = await render_request(agg, channel, sample_context(agg, "check"))
    filled = fill_secrets(request["url"], values, mark=request["mark"])
    await check_tls(agg, channel, filled)
    await _checked_url(agg, filled)
    new_signing = None
    async with agg.cache.transaction():
        if not old and len(await agg.cache.automations.list_channels()) >= MAX_CHANNELS:
            raise ValidationError(field="name", reason=f"at most {MAX_CHANNELS} channels")
        # Only a change to where or how it sends (or to a secret) moves its generation: a rename
        # keeps the messages already queued for it.
        request_parts = ("method", "url", "headers", "content_type", "body", "secret_names", "sign")
        bump = (
            old is None
            or any(given.get(k) != stored.get(k) for k in given)
            or any(getattr(old, part) != getattr(channel, part) for part in request_parts)
        )
        read = (generation if generation is not None else old.generation) if old else -1
        if not await agg.cache.automations.save_channel(channel, read=read, bump=bump):
            raise StaleWriteError(resource_id=channel.id, current_updated_at=None, kind="channel")
        source = secret_source(channel.id)
        for key, value in given.items():
            if value:
                await agg.credential_store.set(source, key, value)
            else:
                await agg.credential_store.delete(source, key)
        if sign and SIGNING_SECRET not in stored:
            new_signing = "whsec_" + secrets.token_hex(24)
            await agg.credential_store.set(source, SIGNING_SECRET, new_signing)
    return await _view(agg, await _channel(agg, channel.id)), new_signing


def _referenced(text: str) -> set[str]:
    return set(re.findall(r"secrets\.([a-z][a-z0-9_]{0,39})", text)) | set(
        re.findall(r"secrets\[['\"]([a-z][a-z0-9_]{0,39})['\"]\]", text)
    )


async def set_channel_enabled(
    agg: AggregatorService, channel_id: str, enabled: bool
) -> ChannelView:
    require_person("manage automation channels")
    channel = await _channel(agg, channel_id)
    await agg.cache.automations.set_channel_enabled(channel_id, enabled, at=agg.clock())
    if enabled:
        agg.automations_changed()
    return await _view(agg, replace(channel, enabled=enabled))


async def delete_channel(agg: AggregatorService, channel_id: str) -> None:
    """The channel, its secrets, and the automations that send to it."""
    require_person("manage automation channels")
    async with agg.cache.transaction():
        if not await agg.cache.automations.delete_channel(channel_id):
            raise NotFoundError(f"channel {channel_id} not found")
        await agg.cache.delete_credentials(secret_source(channel_id))


async def test_channel(agg: AggregatorService, channel_id: str) -> SendResult:
    """Send a sample message through the channel now and say how the receiver answered."""
    require_person("manage automation channels")
    channel = await _channel(agg, channel_id)
    request = await render_request(
        agg, channel, sample_context(agg, "✅ A test from NotesMCP: this channel works.")
    )
    try:
        values = await coherent_secrets(agg, channel)
        method, url, headers, body = built_request(request, values, sign=channel.sign)
        only_private = await check_tls(agg, channel, url)
    except ValidationError as exc:
        return SendResult(None, "", 0, exc.reason)
    result = await send_request(
        method, url, headers, body, allow_private=agg.settings.webhooks_allow_private,
        only_private=only_private,
    )  # fmt: skip
    return replace(result, excerpt=scrubbed(result.excerpt, values) or "",
                   failure=scrubbed(result.failure, values))  # fmt: skip


def presets() -> list[dict[str, Any]]:
    return [
        {"name": p.name, "label": p.label, "method": p.method, "url": p.url,
         "content_type": p.content_type, "body": p.body, "secrets": list(p.secrets),
         "headers": dict(p.headers), "hint": p.hint}
        for p in PRESETS
    ]  # fmt: skip


__all__ = [
    "PRESETS",
    "ChannelView",
    "RenderedRequest",
    "built_request",
    "channel_digest",
    "channel_names",
    "check_tls",
    "coherent_secrets",
    "delete_channel",
    "engine",
    "folded_context",
    "list_channels",
    "presets",
    "render_request",
    "sample_context",
    "save_channel",
    "scrubbed",
    "secret_source",
    "secret_values",
    "set_channel_enabled",
    "test_channel",
]
