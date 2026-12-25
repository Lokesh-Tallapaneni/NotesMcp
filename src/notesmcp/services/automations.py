"""Automations: when an event matches, send a message through a channel.

A person manages them from Settings; an agent (over MCP) may create and edit **drafts** only,
never turn one on, change one that is on, or point one anywhere but a person's channel: an enabled
automation sends this server's data to another site. Preview and backtest render real events and
send nothing, so a rule can be tried on real history before it is turned on.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.automations import StoredAutomation, StoredChannel, StoredRun
from notesmcp.core.automation_events import (
    TRIGGER_NAMES,
    TRIGGERS,
    checked_conditions,
    deleted_item_conflict,
    fields_for,
    passes_simple,
)
from notesmcp.core.errors import NotFoundError, StaleWriteError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.security.scope import (
    current_actor,
    has_scope,
    is_agent,
    require_person,
    require_scope,
)
from notesmcp.services import automation_channels as channels
from notesmcp.services.automation_context import EventContext, contexts_for
from notesmcp.services.automation_templates import TemplateEngine, mask_secrets
from notesmcp.services.items import my_name
from notesmcp.services.pagination import Page, clip_limit, paged_window, query_fingerprint

MAX_AUTOMATIONS: Final[int] = 50
MAX_RUNS_SHOWN: Final[int] = 50
MAX_BACKTEST_DAYS: Final[int] = 30
MAX_BACKTEST_CHANGES: Final[int] = 5_000
BACKTEST_SAMPLES: Final[int] = 20
# A condition over one pass of changes, and a backtest's sample renders, stop after these.
MATCH_SECONDS: Final[float] = 5.0
BACKTEST_SECONDS: Final[float] = 15.0
_PAGE: Final[int] = 500


@dataclass(frozen=True, slots=True)
class AutomationView:
    id: str
    name: str
    enabled: bool
    events: tuple[str, ...]
    conditions: dict[str, Any]
    message: str
    channel_id: str
    channel_name: str
    per_minute: int
    created_by: str
    updated_by: str
    updated_at: str
    disabled_reason: str | None


@dataclass(frozen=True, slots=True)
class Catalog:
    """What an automation can react to, check, say and send through, for the page and agents."""

    triggers: list[dict[str, Any]]
    conditions: dict[str, str]
    channels: list[dict[str, str]]
    presets: list[dict[str, Any]]
    filters: dict[str, str]


@dataclass(frozen=True, slots=True)
class Draft:
    """What an automation does, checked: from a saved one or from a form not saved yet."""

    events: tuple[str, ...]
    conditions: dict[str, Any]
    message: str
    channel: StoredChannel


@dataclass(frozen=True, slots=True)
class Rendered:
    event: str
    at: str
    item_id: str | None
    message: str
    request: Mapping[str, Any] | None
    error: str | None


@dataclass(frozen=True, slots=True)
class Backtest:
    days: int
    changes_read: int
    capped: bool
    matched: int
    per_day: dict[str, int]
    samples: list[Rendered]


_ON_NOW: Final[str] = "a person turned it on meanwhile; an agent changes or removes drafts only"


def _may_change_live() -> bool:
    """Whether the caller is a person with an admin key: the one who reads channels and turns
    automations on, changes, stops or removes them while they are on."""
    return not is_agent(current_actor()) and has_scope("admin")


def _who() -> str:
    actor = current_actor()
    return "you" if actor is None or not is_agent(actor) else f"agent:{actor.label}"


async def _automation(agg: AggregatorService, automation_id: str) -> StoredAutomation:
    found = await agg.cache.automations.get_automation(automation_id)
    if found is None:
        raise NotFoundError(f"automation {automation_id} not found")
    return found


async def _channel(agg: AggregatorService, channel_id: str) -> StoredChannel:
    found = await agg.cache.automations.get_channel(channel_id)
    if found is None:
        raise ValidationError(field="channel_id", reason=f"no channel {channel_id}")
    return found


async def _view(agg: AggregatorService, a: StoredAutomation) -> AutomationView:
    channel = await agg.cache.automations.get_channel(a.channel_id)
    return AutomationView(
        id=a.id,
        name=a.name,
        enabled=a.enabled,
        events=a.events,
        conditions=a.conditions,
        message=a.message,
        channel_id=a.channel_id,
        channel_name=channel.name if channel else "",
        per_minute=a.per_minute,
        created_by=a.created_by,
        updated_by=a.updated_by,
        updated_at=a.updated_at,
        disabled_reason=a.disabled_reason,
    )


_FILTERS: Final[dict[str, str]] = {
    "date(fmt)": "a time in the server's zone, strftime format (default: Fri 25 Dec 15:32)",
    "ago": "a time as '3 hours ago' or 'in 2 days'",
    "markdown_to_text": "Markdown as plain text (links as their text)",
    "escape_html": "text safe inside HTML (a chat's HTML parse mode)",
    "escape_markdown": "text safe inside a chat's MarkdownV2",
    "tojson": "a value as JSON, the way to put text in a JSON body",
    "urlencode": "a value made safe inside a URL",
    "truncate(n)": "cut to n characters",
}


async def catalog(agg: AggregatorService) -> Catalog:
    """The triggers with their template fields, the conditions, the channels (by id and name
    only), the presets and the filters."""
    sources = ", ".join(sorted(agg.sources)) or "none"
    conditions = {
        "projects": "project ids; their sub-projects count too",
        "tags_any": "tag names; the item has at least one",
        "tags_all": "tag names; the item has every one",
        "who": 'who made the change: any of "person", "agent", "source", "system"',
        "sources": f"source names, of: {sources}",
        "kind": '"task" or "note"',
        "assignee": '"set", "none" or "me"',
        "changed_fields": "for item.updated: any of title, body, due_at, project_id, done…",
        "expression": "a Jinja expression over the same fields, true to send",
    }
    triggers = [
        {"name": t.name, "group": t.group, "label": t.label, "description": t.description,
         "fields": [{"path": f.path, "description": f.description, "example": f.example}
                    for f in fields_for([t.name])]}
        for t in TRIGGERS
    ]  # fmt: skip
    return Catalog(triggers, conditions, await channels.channel_names(agg), channels.presets(),
                   dict(_FILTERS))  # fmt: skip


async def checked_draft(
    agg: AggregatorService,
    *,
    events: Sequence[str],
    conditions: Mapping[str, Any],
    message: str,
    channel_id: str,
) -> Draft:
    """The parts of an automation, each checked (a ValidationError names the field)."""
    chosen = tuple(e for e in sorted(set(events)) if e in TRIGGER_NAMES)
    unknown = sorted(set(events) - TRIGGER_NAMES)
    if unknown or not chosen:
        raise ValidationError(
            field="events", reason=f"pick from {sorted(TRIGGER_NAMES)}" + (
                f" ({unknown[0]} is not one)" if unknown else ""
            )
        )  # fmt: skip
    checked = checked_conditions(conditions)
    conflict = deleted_item_conflict(chosen, checked)
    if conflict:
        raise ValidationError(
            field=f"conditions.{conflict}",
            reason="an item deleted for good keeps only its id, so Item deleted cannot be "
            "narrowed by project, tag, source, kind or assignee: drop one of the two",
        )
    for project_id in checked.get("projects", ()):
        if await agg.cache.get_project_row(project_id) is None:
            raise ValidationError(field="conditions.projects", reason=f"no project {project_id}")
    eng = channels.engine(agg)
    if "expression" in checked:
        eng.check_expression(checked["expression"], field="conditions.expression")
    if not message.strip():
        raise ValidationError(field="message", reason="write the message to send")
    channel = await _channel(agg, channel_id)
    # A sample render finds what parsing cannot (an unknown filter, a bad call).
    await eng.render(message, channels.sample_context(agg, ""), field="message")
    return Draft(chosen, checked, message, channel)


async def matching(
    agg: AggregatorService, draft: Draft, changes: Sequence[Mapping[str, Any]]
) -> list[EventContext]:
    """The events of ``changes`` that ``draft``'s triggers and conditions keep."""
    contexts = await contexts_for(agg, changes, wanted=draft.events)
    if not contexts:
        return []
    projects = draft.conditions.get("projects")
    allowed: frozenset[str] | None = None
    if projects:
        tree = await agg.cache.list_project_descendants(projects)
        allowed = frozenset().union(*tree.values())
    me = (await my_name(agg)).get("name") or None
    kept = [
        ctx for ctx in contexts
        if passes_simple(draft.conditions, ctx.values, allowed_projects=allowed, me=me)
    ]  # fmt: skip
    expression = draft.conditions.get("expression")
    if not expression or not kept:
        return kept
    # Off the event loop: each condition has its own small budget, the pass a deadline.
    return await asyncio.to_thread(_by_expression, channels.engine(agg), expression, kept)


def _by_expression(
    eng: TemplateEngine, expression: str, contexts: list[EventContext]
) -> list[EventContext]:
    deadline = time.monotonic() + MATCH_SECONDS
    kept = []
    for ctx in contexts:
        if time.monotonic() > deadline:
            raise ValidationError(
                field="conditions.expression",
                reason=f"took over {MATCH_SECONDS:.0f} seconds over {len(contexts)} events",
            )
        if eng.matches_now(expression, ctx.values, field="conditions.expression"):
            kept.append(ctx)
    return kept


async def render_for(agg: AggregatorService, draft: Draft, ctx: EventContext) -> Rendered:
    """The message and the channel's request for one event, secrets as markers."""
    eng = channels.engine(agg)
    try:
        message = await eng.render(draft.message, ctx.values, field="message")
        request = await channels.render_request(
            agg, draft.channel, {**ctx.values, "message": message}
        )
    except ValidationError as exc:
        return Rendered(ctx.event, ctx.values["event"]["at"], ctx.item_id, "", None,
                        f"{exc.field}: {exc.reason}")  # fmt: skip
    return Rendered(ctx.event, ctx.values["event"]["at"], ctx.item_id, message, request, None)


def _masked(rendered: Rendered) -> Rendered:
    """A rendered event as a preview shows it: secrets as ``{{ secrets.name }}``, and the
    channel's request only to a person's admin key, who alone reads channels (anyone else sees
    the message: a token typed straight into a channel's address or header is theirs to see)."""
    if not _may_change_live():
        error = rendered.error
        if error and not error.startswith("message:"):
            error = "the channel's request could not be built for this event"
        return replace(rendered, request=None, error=error)
    if rendered.request is None:
        return rendered
    request = dict(rendered.request)
    mark = str(request.pop("mark"))
    request.pop("channel", None)  # the digest a run checks at send time, not part of the request
    request["url"] = mask_secrets(request["url"], mark=mark)
    request["body"] = mask_secrets(request["body"], mark=mark)
    request["headers"] = {k: mask_secrets(v, mark=mark) for k, v in request["headers"].items()}
    return replace(rendered, request=request)


async def _recent_changes(agg: AggregatorService, since: datetime) -> tuple[list[Any], bool]:
    """Change-log rows at or after ``since``, oldest first, at most MAX_BACKTEST_CHANGES."""
    rows: list[Any] = []
    before: int | None = None
    while len(rows) < MAX_BACKTEST_CHANGES:
        page = await agg.cache.list_changes(limit=_PAGE, before_id=before, since=since)
        if not page:
            return list(reversed(rows)), False
        rows.extend(page)
        before = int(page[-1]["id"])
        if len(page) < _PAGE:
            return list(reversed(rows)), False
    return list(reversed(rows[:MAX_BACKTEST_CHANGES])), True


async def backtest(agg: AggregatorService, draft: Draft, *, days: int) -> Backtest:
    """How often ``draft`` would have fired over the last ``days``, with the first messages it
    would have sent. Nothing is sent; items are rendered as they are now."""
    if not 1 <= days <= MAX_BACKTEST_DAYS:
        raise ValidationError(field="days", reason=f"1 to {MAX_BACKTEST_DAYS}")
    since = agg.local_day.now() - timedelta(days=days)
    changes, capped = await _recent_changes(agg, since)
    matched = await matching(agg, draft, changes)
    per_day = Counter(
        datetime.fromisoformat(str(c.values["event"]["at"])).astimezone(agg.local_day.zone)
        .date().isoformat()
        for c in matched
    )  # fmt: skip
    samples: list[Rendered] = []
    deadline = time.monotonic() + BACKTEST_SECONDS
    for ctx in reversed(matched[-BACKTEST_SAMPLES:]):
        if time.monotonic() > deadline:
            break
        samples.append(_masked(await render_for(agg, draft, ctx)))
    samples.reverse()
    return Backtest(days, len(changes), capped, len(matched), dict(sorted(per_day.items())),
                    list(reversed(samples)))  # fmt: skip


async def preview(agg: AggregatorService, draft: Draft) -> tuple[Rendered, bool]:
    """The message and request for the newest matching event of the last week (True), else for
    a sample event (False)."""
    changes, _ = await _recent_changes(agg, agg.local_day.now() - timedelta(days=7))
    matched = await matching(agg, draft, changes)
    if matched:
        return _masked(await render_for(agg, draft, matched[-1])), True
    sample = EventContext(0, draft.events[0], None, None, channels.sample_context(agg, ""))
    return _masked(await render_for(agg, draft, sample)), False


async def list_automations(agg: AggregatorService) -> list[AutomationView]:
    return [await _view(agg, a) for a in await agg.cache.automations.list_automations()]


async def page_automations(
    agg: AggregatorService, *, automation_id: str | None, limit: int, cursor: str | None
) -> Page[AutomationView]:
    """Every automation by name, a page at a time, or the one ``automation_id`` names."""
    views = (
        [await get_automation(agg, automation_id)] if automation_id else await list_automations(agg)
    )
    size = clip_limit(limit, MAX_AUTOMATIONS)
    return paged_window(views, cursor, size, query_fingerprint("automations", automation_id))


async def get_automation(agg: AggregatorService, automation_id: str) -> AutomationView:
    return await _view(agg, await _automation(agg, automation_id))


async def save_automation(
    agg: AggregatorService,
    *,
    automation_id: str | None,
    name: str,
    events: Sequence[str],
    conditions: Mapping[str, Any],
    message: str,
    channel_id: str,
    per_minute: int = 20,
    enabled: bool = False,
) -> AutomationView:
    """Create or replace an automation. From an agent it is a draft: one that asks for ``enabled``
    or edits an automation that is on is refused, since only a person turns one on."""
    actor = current_actor()
    agent = actor is not None and is_agent(actor)
    old = await _automation(agg, automation_id) if automation_id else None
    if agent and (enabled or (old is not None and old.enabled)):
        raise ValidationError(
            field="enabled",
            reason="an agent saves drafts; a person turns automations on in Settings › Automations",  # noqa: RUF001
        )
    if enabled or (old is not None and old.enabled):
        # Saving one that is or was on (turning it on, changing what a live one sends and where,
        # or stopping it) is the on/off switch's business: a person's admin key.
        require_person("change an automation that is on")
        require_scope("admin")
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValidationError(field="name", reason="1 to 80 characters")
    if not 1 <= per_minute <= 120:
        raise ValidationError(field="per_minute", reason="1 to 120")
    draft = await checked_draft(
        agg, events=events, conditions=conditions, message=message, channel_id=channel_id
    )
    now = agg.clock().isoformat()
    who = _who()
    stored = StoredAutomation(
        id=old.id if old else new_ulid(),
        name=name,
        enabled=enabled,
        events=draft.events,
        conditions=draft.conditions,
        message=message,
        channel_id=channel_id,
        per_minute=per_minute,
        cursor=0,
        created_by=old.created_by if old else who,
        updated_by=who,
        created_at=old.created_at if old else now,
        updated_at=now,
    )
    async with agg.cache.transaction():
        if not old and len(await agg.cache.automations.list_automations()) >= MAX_AUTOMATIONS:
            raise ValidationError(field="name", reason=f"at most {MAX_AUTOMATIONS} automations")
        # The checks above read the automation earlier; for anyone but a person's admin key the
        # store checks again as it writes, so one turned on meanwhile is never changed by them.
        draft_only = not _may_change_live()
        if not await agg.cache.automations.save_automation(stored, only_draft=draft_only):
            raise ValidationError(field="enabled", reason=_ON_NOW)
    if enabled:
        agg.automations_changed()
    return await get_automation(agg, stored.id)


async def set_enabled(
    agg: AggregatorService, automation_id: str, enabled: bool, *, seen: str | None = None
) -> AutomationView:
    """Turn an automation on (from now: nothing earlier is sent) or off; a person's key only.
    Turning on needs ``seen``, the ``updated_at`` the person reviewed: an edit since (an agent's)
    is refused, so what goes on is what they read."""
    require_person("turn automations on or off")
    if enabled and not seen:
        raise ValidationError(field="updated_at", reason="send the updated_at you reviewed")
    old = await _automation(agg, automation_id)
    changed = await agg.cache.automations.set_automation_enabled(
        automation_id, enabled, seen=seen, by=_who(), at=agg.clock().isoformat()
    )
    if not changed:
        raise StaleWriteError(
            resource_id=automation_id, current_updated_at=old.updated_at, kind="automation"
        )
    if enabled:
        agg.automations_changed()
    return await get_automation(agg, automation_id)


async def delete_automation(agg: AggregatorService, automation_id: str) -> None:
    """Remove an automation and its runs; an agent may remove only a draft."""
    old = await _automation(agg, automation_id)
    agent = is_agent(current_actor())
    if old.enabled and agent:
        raise ValidationError(field="enabled", reason="a person removes an automation that is on")
    if old.enabled:
        require_person("remove an automation that is on")
        require_scope("admin")
    draft_only = not _may_change_live()
    if not await agg.cache.automations.delete_automation(automation_id, only_draft=draft_only):
        raise ValidationError(
            field="enabled",
            reason="only a person's admin key removes an automation that is on or has run",
        )


async def list_runs(agg: AggregatorService, automation_id: str) -> list[StoredRun]:
    """The automation's last runs, newest first (requests are stored with secret markers)."""
    await _automation(agg, automation_id)
    return await agg.cache.automations.list_runs(automation_id, limit=MAX_RUNS_SHOWN)


async def draft_of(agg: AggregatorService, automation_id: str) -> Draft:
    a = await _automation(agg, automation_id)
    return Draft(a.events, a.conditions, a.message, await _channel(agg, a.channel_id))


DESCRIBE_PROMPT: Final[str] = (
    "Please draft a NotesMCP automation for me. It must stay a draft: I review it and turn it "
    "on myself.\n\nWhat I want: {text}\n\nSteps: read automation_catalog for the triggers, the "
    "fields a message can use, the conditions and my channels; pick the channel that fits (ask "
    "me if none does); run try_automation with mode backtest over 7 days to check how often it "
    "fires and what it says; then save it with write_automation (enabled false). Answer with its "
    "name, what it does in one sentence, and what the backtest showed."
)
MAX_DESCRIBE_CHARS: Final[int] = 2_000


async def describe(
    agg: AggregatorService,
    wake: Any,
    sup: Any,
    *,
    owner_prefix: str,
    agent_id: str,
    text: str,
    publish_event: Any,
) -> tuple[str, str]:
    """Ask one of your agents to draft an automation from ``text``, in its direct chat; the agent
    drafts with the automation tools. Answers the chat id and the agent's name."""
    from notesmcp.services import agent_chats
    from notesmcp.services._agent_reads import require_managed_agent

    require_person("ask an agent to draft an automation")
    text = text.strip()
    if not 1 <= len(text) <= MAX_DESCRIBE_CHARS:
        raise ValidationError(field="text", reason=f"1 to {MAX_DESCRIBE_CHARS} characters")
    row = await require_managed_agent(agg.cache, agent_id)
    chat_id = f"{agent_chats.DIRECT_PREFIX}{row.key_prefix}"
    sent = await agent_chats.post_from_owner(
        agg,
        wake,
        owner_prefix=owner_prefix,
        chat_id=chat_id,
        body=DESCRIBE_PROMPT.format(text=text),
        reply_to=None,
        publish_event=publish_event,
    )
    await agent_chats.start_recipients(agg, sup, sent)
    return chat_id, row.name


__all__ = [
    "AutomationView",
    "Backtest",
    "Catalog",
    "Draft",
    "Rendered",
    "backtest",
    "catalog",
    "checked_draft",
    "delete_automation",
    "describe",
    "draft_of",
    "get_automation",
    "list_automations",
    "list_runs",
    "matching",
    "page_automations",
    "preview",
    "render_for",
    "save_automation",
    "set_enabled",
]
