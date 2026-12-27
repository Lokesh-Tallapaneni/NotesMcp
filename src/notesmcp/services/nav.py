"""Navigation read model: sidebar badges and the per-source status list."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any, Final, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.services._shared import project_path
from notesmcp.services.agent_chat_views import count_waiting
from notesmcp.services.catalog import source_display

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor

# How many projects the sidebar lists under the five views; Projects opens the rest.
NAV_PROJECTS: Final = 8


class NavProject(TypedDict):
    id: str
    # Named by path, parent then child, since sibling names repeat.
    name: str
    # Starred by the person; with none starred the list is the busiest projects, unstarred.
    starred: bool


class NavCounts(TypedDict):
    review: int
    inbox: int
    tasks: int
    notes: int
    today: int
    agents: int
    sources: list[dict[str, Any]]
    sources_attention: int
    timezone: str
    timezone_source: str
    projects: list[NavProject]
    # Of review, agents and records, those with something in them; a new workspace hides the rest.
    pages_in_use: list[str]


async def nav_counts(agg: AggregatorService, sup: Supervisor | None = None) -> NavCounts:
    """Sidebar badges: open tasks, notes, items due today, agents' messages to approve and tool
    calls to allow, sources.

    ``timezone`` names the zone whose calendar day "today" means.
    """
    day = agg.local_day
    today = day.today()
    tomorrow = day.start_of(today + timedelta(days=1))
    # Each badge counts through the same filters as the list it opens: the Tasks page lists snoozed
    # tasks, Today and the Notes list hide them until they wake, and none show archived projects.
    tasks = await agg.cache.count_item_rows(is_task=True, done=False, include_snoozed=True)
    notes = await agg.cache.count_item_rows(is_task=False)
    due_today = await agg.cache.count_item_rows(is_task=True, done=False, due_before=tomorrow)
    sources = [
        {
            "name": c.name,
            "state": c.state,
            "last_sync_age_secs": c.last_sync_age_secs,
            "is_remote": c.is_remote,
            **source_display(c.name),
        }
        for c in await agg.list_sources(with_counts=False)
    ]
    # A provider never connected is one Settings offers, not one that needs you.
    attention = sum(1 for s in sources if s["state"] in {"never_synced", "failing", "stale"})
    return {
        "review": await agg.cache.count_unreviewed_changes(),
        "inbox": await agg.cache.count_item_rows(**agg.inbox_query().row_filters()),
        "tasks": tasks,
        "notes": notes,
        "today": due_today,
        "agents": await count_waiting(agg, sup),
        "sources": sources,
        "sources_attention": attention,
        "timezone": day.zone_name,
        "timezone_source": agg.settings.timezone_source,
        "projects": await _busiest_projects(agg),
        "pages_in_use": await pages_in_use(agg),
    }


async def pages_in_use(agg: AggregatorService) -> list[str]:
    """The pages the menus show: Agents always, since it is where the first one is added; Review
    once an AI tool is connected, an agent runs here or one changed something; Records once a
    record type exists."""
    cache = agg.cache
    agents = await cache.has_active_agent_key() or await cache.agents.has_managed_agents()
    in_use = {
        "agents": True,
        "records": bool(await cache.records.list_record_type_projects()),
        "review": agents or await cache.has_agent_changes(),
    }
    return sorted(key for key, used in in_use.items() if used)


async def _busiest_projects(agg: AggregatorService) -> list[NavProject]:
    """The starred projects, in the order starred; with none starred, the busiest ones."""
    rows = {str(r["id"]): r for r in await agg.cache.list_project_rows()}
    # An archived project's items are hidden everywhere, so it leaves the list until restored.
    starred = [
        pid
        for pid in await agg.cache.list_starred_project_ids()
        if pid in rows and not rows[pid]["archived"]
    ]
    ids = starred or (await agg.cache.list_project_ids_by_activity())[:NAV_PROJECTS]
    return [{"id": pid, "name": project_path(pid, rows), "starred": bool(starred)} for pid in ids]
