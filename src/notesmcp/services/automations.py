"""Automations: when an event matches, send a message through a channel.

A person manages them from Settings; an agent (over MCP) may create and edit **drafts** only,
never turn one on, change one that is on, or point one anywhere but a person's channel: an enabled
automation sends this server's data to another site. Preview and backtest render real events and
send nothing, so a rule can be tried on real history before it is turned on.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.automations import StoredAutomation, StoredChannel, StoredRun
from notesmcp.core.automation_events import (
    TRIGGER_NAMES,
    checked_conditions,
    passes_simple,
)
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.security.scope import current_actor, is_agent, require_person
from notesmcp.services import automation_channels as channels
from notesmcp.services.automation_context import EventContext, contexts_for
from notesmcp.services.automation_templates import mask_secrets
from notesmcp.services.items import my_name

MAX_AUTOMATIONS: Final[int] = 50
MAX_RUNS_SHOWN: Final[int] = 50
MAX_BACKTEST_DAYS: Final[int] = 30
MAX_BACKTEST_CHANGES: Final[int] = 5_000
BACKTEST_SAMPLES: Final[int] = 20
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
    request: dict[str, Any] | None
    error: str | None


@dataclass(frozen=True, slots=True)
class Backtest:
    days: int
    changes_read: int
    capped: bool
    matched: int
    per_day: dict[str, int]
    samples: list[Rendered]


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
    )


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
    eng = channels.engine(agg)
    expression = draft.conditions.get("expression")
    kept = []
    for ctx in contexts:
        if not passes_simple(draft.conditions, ctx.values, allowed_projects=allowed, me=me):
            continue
        if expression and not eng.matches(expression, ctx.values, field="conditions.expression"):
            continue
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
    if rendered.request is None:
        return rendered
    request = dict(rendered.request)
    request["url"] = mask_secrets(request["url"])
    request["body"] = mask_secrets(request["body"])
    request["headers"] = {k: mask_secrets(v) for k, v in request["headers"].items()}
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
    samples = [_masked(await render_for(agg, draft, c)) for c in matched[-BACKTEST_SAMPLES:]]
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
        await agg.cache.automations.save_automation(stored)
    if enabled:
        agg.automations_changed()
    return await get_automation(agg, stored.id)


async def set_enabled(agg: AggregatorService, automation_id: str, enabled: bool) -> AutomationView:
    """Turn an automation on (from now: nothing earlier is sent) or off; a person's key only."""
    require_person("turn automations on or off")
    old = await _automation(agg, automation_id)
    await agg.cache.automations.save_automation(
        replace(old, enabled=enabled, updated_by=_who(), updated_at=agg.clock().isoformat())
    )
    if enabled:
        agg.automations_changed()
    return await get_automation(agg, automation_id)


async def delete_automation(agg: AggregatorService, automation_id: str) -> None:
    """Remove an automation and its runs; an agent may remove only a draft."""
    old = await _automation(agg, automation_id)
    actor = current_actor()
    if old.enabled and actor is not None and is_agent(actor):
        raise ValidationError(field="enabled", reason="a person removes an automation that is on")
    await agg.cache.automations.delete_automation(automation_id)


async def list_runs(agg: AggregatorService, automation_id: str) -> list[StoredRun]:
    """The automation's last runs, newest first (requests are stored with secret markers)."""
    await _automation(agg, automation_id)
    return await agg.cache.automations.list_runs(automation_id, limit=MAX_RUNS_SHOWN)


async def draft_of(agg: AggregatorService, automation_id: str) -> Draft:
    a = await _automation(agg, automation_id)
    return Draft(a.events, a.conditions, a.message, await _channel(agg, a.channel_id))


__all__ = [
    "AutomationView",
    "Backtest",
    "Draft",
    "Rendered",
    "backtest",
    "checked_draft",
    "delete_automation",
    "describe",
    "draft_of",
    "get_automation",
    "list_automations",
    "list_runs",
    "matching",
    "preview",
    "render_for",
    "save_automation",
    "set_enabled",
]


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
