"""What the person reads of automations that ask an agent: the Runs list on the Agents page, one
run before it starts, and what one automation did.

A run that started is an ordinary conversation (``agent_chat_views``); these name its automation
and say how it stands, in the words both the web and the phone show.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING, Final

from notesmcp.agent_sessions.managed import STOPPED_BY_YOU
from notesmcp.cache.automation_agents import StoredAgentRun
from notesmcp.cache.automations import StoredAutomation
from notesmcp.core.automation_events import trigger_label
from notesmcp.core.errors import NotFoundError
from notesmcp.security.scope import require_person, require_scope
from notesmcp.services._agent_reads import ChatAsking
from notesmcp.services.automation_agent_runs import ASK_EXPIRES, SKIPPED_BY_YOU, require_run

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.core.clock import LocalDay

RUNS_SHOWN: Final[int] = 10
RUNS_OF_ONE: Final[int] = 500
CHART_DAYS: Final[int] = 14
_WEEK: Final = timedelta(days=7)

# What a run did, by the change log's op; an op not named here counts as an edit.
_OTHER: Final[str] = "Edited"
_DID: Final[Mapping[str, str]] = {
    "add_item": "Created",
    "mark_done": "Completed",
    "mark_undone": "Reopened",
    "add_comment": "Commented on",
    "add_tags": "Tagged",
    "remove_tags": "Untagged",
    "set_priority": "Priority set",
    "set_due": "Due date set",
    "set_assignee": "Assigned",
    "set_project": "Moved",
    "set_parent": "Moved",
    "add_dependency": "Linked",
    "remove_dependency": "Unlinked",
    "archive_item": "Archived",
    "restore_item": "Restored",
}


@dataclass(frozen=True, slots=True)
class RunView:
    """One run as a row: what started it, how it stands in words, and where to read it."""

    id: str
    automation_id: str
    title: str
    event: str
    # waiting, queued, working, done, skipped or failed.
    status: str
    status_text: str
    agent_id: str
    agent_name: str
    item_id: str | None
    record_id: str | None
    chat_id: str | None
    changes: int
    # What its agent asks to do and waits for, while it works; None when it asks nothing.
    asking: ChatAsking | None
    at: str


@dataclass(frozen=True, slots=True)
class OngoingChat:
    """The runs of an automation that keeps one conversation, as one row."""

    chat_id: str
    runs: int
    status: str
    status_text: str
    asking: ChatAsking | None
    at: str


@dataclass(frozen=True, slots=True)
class RunGroup:
    automation_id: str
    name: str
    enabled: bool
    waiting: int
    runs_this_week: int
    ongoing: OngoingChat | None
    runs: list[RunView]
    # Ended runs past the listed ones; read them with the automation's id.
    more: int


@dataclass(frozen=True, slots=True)
class RunsView:
    groups: list[RunGroup]
    waiting: int


@dataclass(frozen=True, slots=True)
class RunPage:
    """A run with what its agent is or will be told."""

    run: RunView
    automation_name: str
    prompt: str
    about: str
    queued_at: str
    # When a run that waits for the person is skipped.
    expires_at: str | None


@dataclass(frozen=True, slots=True)
class DayCount:
    date: str
    ran: int
    skipped: int


@dataclass(frozen=True, slots=True)
class DidCount:
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class Overview:
    """What one automation did over the last ``CHART_DAYS`` days."""

    automation_id: str
    name: str
    enabled: bool
    agent_name: str
    start: str | None
    waiting: int
    ran: int
    skipped: int
    # Runs that failed before their agent was told.
    not_started: int
    # The median time from start to end; None before a run ended.
    usual_seconds: int | None
    days: list[DayCount]
    did: list[DidCount]
    changes: int
    # Where Open goes: the run that waits longest, else the newest.
    open_run: RunView | None


def status_text(run: StoredAgentRun, changes: int = 0) -> str:
    """How the run stands, in the words the web and the phone show."""
    match run.status:
        case "waiting":
            return "Waits for you"
        case "queued":
            return run.reason or "Starts next"
        case "working":
            return "Working"
        case "done":
            if not changes:
                return "Done"
            return f"Done, {changes} change{'' if changes == 1 else 's'}"
        case "skipped":
            return f"Skipped {'' if run.reason == SKIPPED_BY_YOU else 'because '}{run.reason}"
    return "Stopped by you" if run.reason == STOPPED_BY_YOU else f"Failed: {run.reason}"


def _at(run: StoredAgentRun) -> str:
    return run.ended_at or run.started_at or run.queued_at


def _asking(sup: Supervisor | None, run: StoredAgentRun) -> ChatAsking | None:
    if sup is None or run.status != "working" or run.chat_id is None:
        return None
    view = sup.current_progress(run.agent_id, run.chat_id)
    asking = view.asking if view is not None else None
    if not asking:
        return None
    return ChatAsking(asking["id"], run.agent_name, asking["label"], asking["at"])


def _view(run: StoredAgentRun, changes: Mapping[str, int], sup: Supervisor | None) -> RunView:
    count = sum(changes.values())
    return RunView(
        id=run.id,
        automation_id=run.automation_id,
        title=run.title,
        event=trigger_label(run.event),
        status=run.status,
        status_text=status_text(run, count),
        agent_id=run.agent_id,
        agent_name=run.agent_name,
        item_id=run.item_id,
        record_id=run.record_id,
        chat_id=run.chat_id,
        changes=count,
        asking=_asking(sup, run),
        at=_at(run),
    )


def _check() -> None:
    require_person("see the runs of automations")
    require_scope("admin")


async def runs_view(
    agg: AggregatorService, sup: Supervisor | None, *, automation_id: str | None = None
) -> RunsView:
    """Each automation's runs, those that wait for the person first and then the latest; with
    ``automation_id`` all the kept runs of that one."""
    _check()
    cache = agg.cache
    store = cache.automation_agents
    automations = {a.id: a for a in await cache.automations.list_automations()}
    if automation_id is not None and automation_id not in automations:
        raise NotFoundError(f"automation not found: {automation_id}")
    kept = await store.list_recent_agent_runs(
        per_automation=RUNS_OF_ONE if automation_id else RUNS_SHOWN, automation_id=automation_id
    )
    changes = await store.count_changes_in_runs([r.id for r in kept if r.started_at])
    counts = await store.count_runs_by_automation(agg.clock() - _WEEK)
    by_automation: dict[str, list[StoredAgentRun]] = {}
    for run in kept:
        by_automation.setdefault(run.automation_id, []).append(run)
    groups = [
        _group(automations[key], runs, counts.get(key, (0, 0, 0)), changes, sup)
        for key, runs in by_automation.items()
        if key in automations
    ]
    newest = {key: max(_at(r) for r in runs) for key, runs in by_automation.items()}
    groups.sort(key=lambda g: newest[g.automation_id], reverse=True)
    groups.sort(key=lambda g: g.waiting == 0)
    return RunsView(groups=groups, waiting=sum(g.waiting for g in groups))


def _group(
    automation: StoredAutomation,
    runs: Sequence[StoredAgentRun],
    counts: tuple[int, int, int],
    changes: Mapping[str, Mapping[str, int]],
    sup: Supervisor | None,
) -> RunGroup:
    waiting, week, kept = counts
    order = {"waiting": 0, "working": 1, "queued": 2}
    listed = sorted(runs, key=lambda r: order.get(r.status, 3))
    ongoing = None
    if automation.agent is not None and automation.agent.chat == "one":
        ongoing = _ongoing([r for r in listed if r.chat_id is not None], sup, kept)
        if ongoing is not None:
            listed = [r for r in listed if r.chat_id != ongoing.chat_id]
    return RunGroup(
        automation_id=automation.id,
        name=automation.name,
        enabled=automation.enabled,
        waiting=waiting,
        runs_this_week=week,
        ongoing=ongoing,
        runs=[_view(r, changes.get(r.id, {}), sup) for r in listed],
        more=max(0, kept - len(runs)),
    )


def _ongoing(
    runs: Sequence[StoredAgentRun], sup: Supervisor | None, kept: int
) -> OngoingChat | None:
    if not runs:
        return None
    latest = max(runs, key=lambda r: r.started_at or "")
    mine = [r for r in runs if r.chat_id == latest.chat_id]
    text = status_text(latest)
    if latest.status == "done":
        text = f"Done, {len(mine)} run{'' if len(mine) == 1 else 's'}"
        if kept > len(runs) and len(mine) >= RUNS_SHOWN:
            text = f"Done, {len(mine)}+ runs"
    return OngoingChat(
        chat_id=str(latest.chat_id),
        runs=len(mine),
        status=latest.status,
        status_text=text,
        asking=_asking(sup, latest),
        at=_at(latest),
    )


async def run_page(agg: AggregatorService, sup: Supervisor | None, run_id: str) -> RunPage:
    """One run: its prompt, what the agent is told of the item, and until when it waits."""
    _check()
    cache = agg.cache
    run = await require_run(cache, run_id)
    automation = await cache.automations.get_automation(run.automation_id)
    changes = await cache.automation_agents.count_changes_in_runs([run_id])
    expires = datetime.fromisoformat(run.queued_at) + ASK_EXPIRES
    return RunPage(
        run=_view(run, changes.get(run_id, {}), sup),
        automation_name=automation.name if automation else "",
        prompt=run.prompt,
        about=run.about,
        queued_at=run.queued_at,
        expires_at=expires.isoformat() if run.status == "waiting" else None,
    )


async def pages_of_messages(
    cache: UnifiedCache, message_ids: Collection[str]
) -> dict[str, RunPage]:
    """The run behind each of these messages that is a run's prompt, for its conversation."""
    runs = await cache.automation_agents.get_runs_of_messages(message_ids)
    if not runs:
        return {}
    changes = await cache.automation_agents.count_changes_in_runs([r.id for r in runs.values()])
    return {
        message: RunPage(
            run=_view(run, changes.get(run.id, {}), None),
            automation_name="",
            prompt=run.prompt,
            about=run.about,
            queued_at=run.queued_at,
            expires_at=None,
        )
        for message, run in runs.items()
    }


async def overview(agg: AggregatorService, sup: Supervisor | None, automation_id: str) -> Overview:
    """What one automation did: runs and skips per day, how long a run takes, what it changed."""
    _check()
    cache = agg.cache
    automation = await cache.automations.get_automation(automation_id)
    if automation is None:
        raise NotFoundError(f"automation not found: {automation_id}")
    store, day = cache.automation_agents, agg.local_day
    first = day.today() - timedelta(days=CHART_DAYS - 1)
    runs = await store.list_agent_runs_since(automation_id, day.start_of(first))
    ran = [r for r in runs if r.started_at is not None]
    skipped = [r for r in runs if r.started_at is None and r.status == "skipped"]
    changes = await store.count_changes_in_runs([r.id for r in ran])
    did: Counter[str] = Counter()
    for ops in changes.values():
        for op, count in ops.items():
            did[_DID.get(op, _OTHER)] += count
    per_day = Counter(_day(day, r.started_at) for r in ran)
    skips = Counter(_day(day, r.ended_at) for r in skipped)
    dates = [first + timedelta(days=n) for n in range(CHART_DAYS)]
    took = [
        (datetime.fromisoformat(r.ended_at) - datetime.fromisoformat(r.started_at)).total_seconds()
        for r in ran
        if r.status == "done" and r.started_at and r.ended_at
    ]
    newest = await store.list_recent_agent_runs(per_automation=1, automation_id=automation_id)
    waiting = [r for r in newest if r.status == "waiting"]
    target = waiting[-1] if waiting else newest[0] if newest else None
    agent = automation.agent
    return Overview(
        automation_id=automation.id,
        name=automation.name,
        enabled=automation.enabled,
        agent_name=agent.agent_name if agent else "",
        start=agent.start if agent else None,
        waiting=len(waiting),
        ran=len(ran),
        skipped=len(skipped),
        not_started=sum(r.started_at is None and r.status == "failed" for r in runs),
        usual_seconds=round(median(took)) if took else None,
        days=[DayCount(d.isoformat(), per_day[d], skips[d]) for d in dates],
        did=[DidCount(label, count) for label, count in did.most_common()],
        changes=sum(did.values()),
        open_run=_view(target, changes.get(target.id, {}), sup) if target else None,
    )


def _day(day: LocalDay, at: str | None) -> date | None:
    return day.date_of(datetime.fromisoformat(at)) if at else None


__all__ = [
    "Overview",
    "RunPage",
    "RunView",
    "RunsView",
    "overview",
    "pages_of_messages",
    "run_page",
    "runs_view",
    "status_text",
]
