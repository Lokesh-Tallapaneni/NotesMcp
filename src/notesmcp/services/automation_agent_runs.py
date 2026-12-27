"""Automations that ask an agent: queue a run per matching event, then start it when its limits
allow and end it with the agent's turn.

Queueing is part of the automation job, which one process per database runs. Starting needs the
running agents, so the server that holds them does it (``run_loop``). Every step is one
conditional write, so a restart or a second pass never starts a run twice or loses one.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from notesmcp.agents.chat_routing import LOOPBACK_PREFIX
from notesmcp.aggregator.event_context import EventContext
from notesmcp.cache._automation_rows import (
    AgentAction,
    NewAgentRun,
    RunWindow,
    StoredAgentRun,
    StoredAutomation,
)
from notesmcp.core.errors import ConflictError, NotesMCPError, NotFoundError, ValidationError
from notesmcp.core.ulid import new_ulid
from notesmcp.security.scope import require_person, require_scope
from notesmcp.services import agent_chats, agent_conversations
from notesmcp.services._agent_reads import require_managed_agent

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache import StoredManagedAgent
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

STARTS: Final = ("ask", "auto")
CHATS: Final = ("new", "one")
MAX_PER_HOUR: Final[int] = 60
# An unanswered ask is skipped after this long.
ASK_EXPIRES: Final = timedelta(hours=24)
# With this many runs not started, an automation stops reading the log: what follows stays
# there, unread and kept from pruning, until the queue is shorter.
MAX_UNSTARTED: Final[int] = 100
MAX_ABOUT_CHARS: Final[int] = 8_000
MAX_RUN_TITLE: Final[int] = 200
_STARTS_PER_PASS: Final[int] = 20
_LOOP_SECONDS: Final[float] = 3.0
_HOUR: Final = timedelta(hours=1)

SKIPPED_BY_YOU: Final[str] = "by you"
NOT_ANSWERED: Final[str] = "nobody answered in 24 hours"
AGENT_DELETED: Final[str] = "{name} was deleted"
_LOG_EVENT: Final[str] = "agent_run"


# What is asked ---------------------------------------------------------------------------------


async def checked_action(agg: AggregatorService, given: Mapping[str, Any]) -> AgentAction:
    """The agent part of an automation, each value checked."""
    unknown = sorted(set(given) - {"agent_id", "start", "chat", "per_hour"})
    if unknown:
        raise ValidationError(field=f"agent.{unknown[0]}", reason="not a setting of an agent")
    agent_id = given.get("agent_id")
    if not isinstance(agent_id, str) or not agent_id:
        raise ValidationError(field="agent.agent_id", reason="pick an agent")
    start, chat = given.get("start", "ask"), given.get("chat", "new")
    if start not in STARTS:
        raise ValidationError(field="agent.start", reason='"ask" or "auto"')
    if chat not in CHATS:
        raise ValidationError(field="agent.chat", reason='"new" or "one"')
    per_hour = given.get("per_hour", 10)
    if type(per_hour) is not int or not 1 <= per_hour <= MAX_PER_HOUR:
        raise ValidationError(field="agent.per_hour", reason=f"1 to {MAX_PER_HOUR}")
    try:
        row = await require_managed_agent(agg.cache, agent_id)
    except NotFoundError as exc:
        raise ValidationError(field="agent.agent_id", reason=f"no agent {agent_id}") from exc
    return AgentAction(row.id, row.name, str(start), str(chat), per_hour)


@dataclass(frozen=True, slots=True)
class Subject:
    """What started a run, as the agent and the page are told: a title and what is known of it."""

    title: str
    about: str


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def subject_of(ctx: EventContext) -> Subject:
    values = ctx.values
    head = f"{values['event']['label']} by {values['who']['name']}, {values['event']['at_text']}"
    if ctx.record_id is not None or ctx.event.startswith("record."):
        record = values["record"]
        facts = [f"{record['type']} in {record['project']}"] if record["type"] else []
        lines = [
            f"{name}: {value}" for name, value in record["fields"].items() if value not in ("", [])
        ]
        title = str(record["title"]) or "(a record)"
        text = "\n".join(lines)
    else:
        item = values["item"]
        facts = _item_facts(item)
        title = " ".join(p for p in (str(item.get("ref") or ""), str(item["title"])) if p)
        text = str(item.get("body") or "")
        if comment := (values.get("comment") or {}).get("body"):
            text = f"The comment: {comment}\n\n{text}"
    about = "\n".join([". ".join([head, *facts]) + ".", *([text] if text.strip() else [])])
    return Subject(_cut(" ".join(title.split()), MAX_RUN_TITLE), _cut(about, MAX_ABOUT_CHARS))


def _item_facts(item: Mapping[str, Any]) -> list[str]:
    if "kind" not in item:  # deleted for good: the log knows its id alone
        return []
    kind = "Task" if item["kind"] == "task" else "Note"
    named = (
        ("Tags", ", ".join(item["tags"])),
        ("Priority", item["priority"]),
        ("Due", item["due_text"]),
        ("Assigned to", item["assignee"]),
    )
    return [
        f"{kind} in {item['project']}" if item["project"] else kind,
        *(f"{label}: {value}" for label, value in named if value),
    ]


# Changes made by runs --------------------------------------------------------------------------


def _inside(window: RunWindow, at: datetime) -> bool:
    ended = window.ended_at
    return datetime.fromisoformat(window.started_at) <= at and (
        ended is None or at <= datetime.fromisoformat(ended)
    )


async def without_run_changes(
    cache: UnifiedCache,
    changes: Sequence[Mapping[str, Any]],
    records: Sequence[Mapping[str, Any]],
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """Both logs' rows without what an agent changed while it worked on a run, so a run never
    starts another run, of this automation or any other."""
    by_agents = [str(c["at"]) for c in changes if c.get("by_agent")]
    by_agents += [str(r["at"]) for r in records if r["actor_kind"] == "agent"]
    if not by_agents:
        return list(changes), list(records)
    windows = await cache.automation_agents.list_run_windows(min(by_agents))
    if not windows:
        return list(changes), list(records)

    def in_a_run(row: Mapping[str, Any], who: str, names: str) -> bool:
        at = datetime.fromisoformat(str(row["at"]))
        return any(getattr(w, names) == who and _inside(w, at) for w in windows)

    return (
        [c for c in changes
         if not (c.get("by_agent") and in_a_run(c, str(c["actor_prefix"]), "prefix"))],
        [r for r in records
         if not (r["actor_kind"] == "agent" and in_a_run(r, str(r["actor"]), "label"))],
    )  # fmt: skip


# Queueing --------------------------------------------------------------------------------------


def new_run(
    automation: StoredAutomation,
    action: AgentAction,
    agent: StoredManagedAgent,
    ctx: EventContext,
    prompt: str,
    error: str | None,
) -> NewAgentRun:
    subject = subject_of(ctx)
    if error is None and not prompt.strip():
        error = "the prompt came out empty for this event"
    status = "waiting" if action.start == "ask" else "queued"
    return NewAgentRun(
        id=new_ulid(),
        automation_id=automation.id,
        agent_id=agent.id,
        agent_name=agent.name,
        agent_prefix=agent.key_prefix,
        event=ctx.event,
        item_id=ctx.item_id,
        record_id=ctx.record_id,
        title=subject.title,
        prompt=prompt,
        about=subject.about,
        status=status if error is None else "failed",
        reason=error,
    )


async def announce(
    agg: AggregatorService, run_id: str, automation_id: str, status: str, **notify: str
) -> None:
    """Tell open pages once the write under way has committed. ``notify`` says what now waits for
    the person, for a page that shows no runs."""
    event: dict[str, object] = {
        "type": _LOG_EVENT, "id": run_id, "automation": automation_id, "status": status,
    }  # fmt: skip
    if notify:
        event["notify"] = notify
    await agg.cache.defer_until_commit(lambda: agg.publish_event(event))


# Starting and ending ---------------------------------------------------------------------------


async def run_loop(agg: AggregatorService, wake: WakeRegistry, sup: Supervisor) -> None:
    """Move runs on for as long as this server runs the agents; one bad pass is logged."""
    while True:
        await asyncio.sleep(_LOOP_SECONDS)
        if not sup.runs_agents:
            continue
        try:
            await advance(agg, wake, sup)
        except Exception:
            logger.exception("automation_agent_runs_failed")


async def advance(agg: AggregatorService, wake: WakeRegistry, sup: Supervisor | None) -> int:
    """End the runs whose turn ended, skip asks nobody answered, start what may start now;
    answers how many started."""
    store = agg.cache.automation_agents
    if not await store.has_open_agent_runs():
        return 0
    now = agg.clock()
    await _settle(agg)
    if await store.expire_agent_runs(now - ASK_EXPIRES, reason=NOT_ANSWERED, at=now):
        await agg.publish_event({"type": _LOG_EVENT, "status": "skipped"})
    return await _start_queued(agg, wake, sup, now)


async def _settle(agg: AggregatorService) -> None:
    cache = agg.cache
    working = await cache.automation_agents.list_open_agent_runs("working", limit=500)
    turns = await cache.agents.get_latest_turns([r.message_id for r in working if r.message_id])
    for run in working:
        ended = await _ended(cache, run, turns.get(run.message_id or ""), agg.clock())
        if ended is None:
            continue
        status, reason, at = ended
        if await cache.automation_agents.end_agent_run(
            run.id, status, was=("working",), reason=reason, at=at
        ):
            await announce(agg, run.id, run.automation_id, status)


async def _ended(
    cache: UnifiedCache, run: StoredAgentRun, turn: Any, now: datetime
) -> tuple[str, str | None, str] | None:
    """How a working run ended (its status, why, when); None while its turn goes on."""
    if await cache.agents.get_managed_agent(run.agent_id) is None:
        return "failed", AGENT_DELETED.format(name=run.agent_name), now.isoformat()
    message = await cache.agents.get_chat_message(run.message_id) if run.message_id else None
    if message is None:
        return "skipped", "its prompt was removed before the agent read it", now.isoformat()
    if turn is None:
        return ("done", None, message.acked_at) if message.acked_at else None
    if turn.outcome == "done":
        return "done", None, turn.ended_at or now.isoformat()
    # Unread after a failed turn means another attempt is coming.
    if turn.outcome in {"failed", "timed_out"} and message.acked_at is not None:
        return "failed", turn.error or "the agent did not answer", turn.ended_at or now.isoformat()
    return None


async def _start_queued(
    agg: AggregatorService, wake: WakeRegistry, sup: Supervisor | None, now: datetime
) -> int:
    cache = agg.cache
    store = cache.automation_agents
    queued = await store.list_open_agent_runs("queued", limit=MAX_UNSTARTED * 10)
    if not queued:
        return 0
    working = await store.list_open_agent_runs("working", limit=500)
    busy_items = {r.item_id or r.record_id for r in working} - {None}
    busy = {r.automation_id for r in working}
    automations = {a.id: a for a in await cache.automations.list_automations()}
    agents = {a.id: a for a in await cache.agents.list_managed_agents()}
    hour = {
        a: await store.count_started_since(a, now - _HOUR)
        for a in {r.automation_id for r in queued}
    }
    started = 0
    for run in queued:
        if started >= _STARTS_PER_PASS:
            break
        automation, agent = automations.get(run.automation_id), agents.get(run.agent_id)
        action = automation.agent if automation else None
        if automation is None or action is None:
            continue
        if agent is None:
            await _end_unstarted(agg, run, "failed", AGENT_DELETED.format(name=run.agent_name))
            continue
        about = run.item_id or run.record_id
        hold = None
        if not agent.enabled and not run.by_person:
            hold = f"{agent.name} is stopped"
        elif hour[automation.id] >= action.per_hour:
            hold = f"At most {action.per_hour} an hour start"
        elif about in busy_items:
            hold = "Another run works on this"
        elif action.chat == "one" and automation.id in busy:
            hold = "The run before it goes first"
        if hold is not None:
            if await store.hold_agent_run(run.id, hold):
                await announce(agg, run.id, run.automation_id, "queued")
            if action.chat == "one":
                busy.add(automation.id)  # in order: a later run never passes this one
            continue
        if await _start(agg, wake, sup, automation, action, run, now):
            started += 1
            hour[automation.id] += 1
            busy.add(automation.id)
            if about is not None:
                busy_items.add(about)
    return started


async def _start(
    agg: AggregatorService,
    wake: WakeRegistry,
    sup: Supervisor | None,
    automation: StoredAutomation,
    action: AgentAction,
    run: StoredAgentRun,
    now: datetime,
) -> bool:
    """Post the run's prompt in its conversation, all in one block with taking the run."""
    cache = agg.cache
    store = cache.automation_agents
    try:
        async with cache.transaction():
            if not await store.begin_agent_run(run.id, at=now):
                return False
            chat_id = None
            if action.chat == "one":
                chat_id = await store.get_ongoing_chat(automation.id, run.agent_prefix)
            if chat_id is None:
                title = automation.name if action.chat == "one" else run.title
                made = await agent_conversations.start_agent_conversation(
                    agg, run.agent_id, title=_cut(title, agent_conversations.MAX_TITLE),
                    publish_event=agg.publish_event,
                )  # fmt: skip
                chat_id = made.chat.id
                await store.add_automation_chat(chat_id, automation.id)
            sent = await agent_chats.post_from_owner(
                agg, wake, owner_prefix=LOOPBACK_PREFIX, chat_id=chat_id, body=run.prompt,
                reply_to=None, publish_event=agg.publish_event,
            )  # fmt: skip
            await store.set_agent_run_message(
                run.id, chat_id=chat_id, message_id=sent.messages[0].id
            )
            await announce(agg, run.id, automation.id, "working")
    except NotesMCPError as exc:
        logger.warning("automation_agent_run_not_started",
                       extra={"run_id": run.id, "error": str(exc)})  # fmt: skip
        await _end_unstarted(agg, run, "failed", str(exc)[:300])
        return False
    if run.by_person:
        # Run on a stopped agent asks it to answer, as writing to it does.
        await agent_chats.start_recipients(agg, sup, sent)
    return True


async def _end_unstarted(
    agg: AggregatorService, run: StoredAgentRun, status: str, reason: str
) -> bool:
    ended = await agg.cache.automation_agents.end_agent_run(
        run.id, status, was=("waiting", "queued"), reason=reason, at=agg.clock().isoformat()
    )
    if ended:
        await announce(agg, run.id, run.automation_id, status)
    return ended


# The person's answer ---------------------------------------------------------------------------


async def require_run(cache: UnifiedCache, run_id: str) -> StoredAgentRun:
    run = await cache.automation_agents.get_agent_run(run_id)
    if run is None:
        raise NotFoundError(f"run not found: {run_id}")
    return run


async def approve_run(
    agg: AggregatorService, wake: WakeRegistry, sup: Supervisor | None, run_id: str
) -> None:
    """Run: start a waiting run now, or as soon as its limits allow."""
    require_person("start an automation's run")
    require_scope("admin")
    run = await require_run(agg.cache, run_id)
    if not await agg.cache.automation_agents.approve_agent_run(run_id):
        raise ConflictError("that run no longer waits for you", details={"run": run_id})
    await announce(agg, run_id, run.automation_id, "queued")
    if sup is not None:
        await advance(agg, wake, sup)


async def skip_run(agg: AggregatorService, run_id: str) -> None:
    """Skip: a run that has not started never does."""
    require_person("skip an automation's run")
    require_scope("admin")
    run = await require_run(agg.cache, run_id)
    if not await _end_unstarted(agg, run, "skipped", SKIPPED_BY_YOU):
        raise ConflictError("that run has already started or ended", details={"run": run_id})


__all__ = [
    "AGENT_DELETED",
    "ASK_EXPIRES",
    "MAX_UNSTARTED",
    "NOT_ANSWERED",
    "SKIPPED_BY_YOU",
    "Subject",
    "advance",
    "announce",
    "approve_run",
    "checked_action",
    "new_run",
    "require_run",
    "run_loop",
    "skip_run",
    "subject_of",
    "without_run_changes",
]
