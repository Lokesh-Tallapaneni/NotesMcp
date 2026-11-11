"""Ranking and scope-resolution helpers shared by the console view.

Lifted out of the route closure so the scoring rules and the (scope + filter
→ item list) mapping can be unit-tested directly, without spinning up a
Veloce app.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Final, TypeVar

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import SearchFilters
from notesmcp.core.models import Item, ItemQuery
from notesmcp.web.guards import WriteService

T = TypeVar("T")

# Per-source memoization TTL for the KPI-rail summaries. Bucketed by 30s so
# live-typing in the search palette stays snappy but a freshly-created item
# is visible within a minute.
_SUMMARY_TTL_SECS: Final[int] = 30
# Ceiling on concurrent DB round-trips per /console render. The 10-scope
# fan-out in _console_scope_summaries used to fire bare create_task calls
# — 100 concurrent renders → 1000 parallel queries → exhausted the
# Postgres pool (default max=10). A per-render Semaphore keeps the fan-out
# useful for parallelism while capping the peak. 6 leaves room for other
# routes to share the pool during a burst.
_CONSOLE_FANOUT_CONCURRENCY: Final[int] = 6

# Console-summary cache shape — owned by the console register() so each
# app instance keeps its own cache.
SummaryCache = dict[str | None, tuple[float, dict[str, dict[str, Any]]]]


def _rank_score(item: Item, now: datetime) -> int:
    """Sort key for the rank column — 'why is this row at the top?'.

    Overdue dominates (up to 100), then due-soon, then stale-penalty.
    Done items drop to 0. Formula printed in the rank tooltip so a user
    can see WHY without opening the drawer.
    """
    if item.done:
        return 0
    s = 0
    if item.due_at is not None:
        due = item.due_at if item.due_at.tzinfo else item.due_at.replace(tzinfo=UTC)
        d = (due - now).days
        if d < 0:
            s += min(100, -d * 20)
        elif d == 0:
            s += 60
        elif d <= 3:
            s += 30
        elif d <= 7:
            s += 10
    updated = item.updated_at if item.updated_at.tzinfo else item.updated_at.replace(tzinfo=UTC)
    stale_days = (now - updated).days
    if stale_days > 14:
        s += min(30, ((stale_days - 14) // 7) * 10)
    return max(0, s)


def _spark_bins(items: Sequence[Item], now: datetime, days: int = 7) -> list[int]:
    """Bucket item.updated_at over the trailing ``days`` days into a sparkline."""
    bins = [0] * days
    for it in items:
        u = it.updated_at
        if u is None:
            continue
        u = u if u.tzinfo else u.replace(tzinfo=UTC)
        age = (now - u).days
        if 0 <= age < days:
            bins[days - 1 - age] += 1
    return bins


async def _tag_id_for(svc: WriteService, name: str) -> str | None:
    """Resolve a tag name to its id, or None if unknown."""
    for t in await svc.list_tags():
        if t.name == name:
            return t.id
    return None


_SEARCH_WINDOW = 1000
_STALE_DAYS = 14


def _scope_filters(scope: str, now: datetime) -> SearchFilters | None:
    """Constraints a console scope puts on search results (scopes without a clear rule add none)."""
    if scope == "ready":
        return SearchFilters(is_task=True, done=False, ready_only=True)
    if scope == "inbox":
        return SearchFilters(no_project=True)
    if scope == "stale":
        return SearchFilters(
            is_task=True, done=False, updated_before=now - timedelta(days=_STALE_DAYS)
        )
    if scope == "assigned":
        return SearchFilters(assigned_to_me=True)
    return None


async def _console_scope_items(
    svc: WriteService,
    scope: str,
    *,
    source: str | None,
    project_id: str | None,
    tag: str | None,
    q: str | None,
) -> list[Item]:
    """Resolve the (scope + filter) → item list."""
    if q:
        # Search stays inside the selected scope: the scope's constraints become SQL filters.
        if isinstance(svc, AggregatorService):
            return list(
                await svc.search(
                    q,
                    limit=_SEARCH_WINDOW,
                    source=source,
                    filters=_scope_filters(scope, datetime.now(UTC)),
                )
            )
        return list(await svc.search(q, limit=_SEARCH_WINDOW, source=source))
    if project_id:
        return list(
            await svc.find_items(
                ItemQuery(project_id=project_id, limit=1000),  # type: ignore[arg-type]
                source=source,
            )
        )
    if tag:
        tag_map = {t.name: t.id for t in await svc.list_tags()}
        if tag not in tag_map:
            return []
        return list(
            await svc.find_items(
                ItemQuery(tag_ids=frozenset([tag_map[tag]]), limit=1000), source=source
            )
        )
    if scope == "ready":
        return list(await svc.ready_to_work(limit=200, source=source))
    if scope == "inbox":
        return list(await svc.inbox(source=source))
    if scope == "stale":
        return list(await svc.stale_open_tasks(14, limit=200, source=source))
    if scope == "assigned" and isinstance(svc, AggregatorService):
        return list(await svc.find_assigned_to_me(source=source))
    if scope == "doing":
        # Convention: items carrying a "#doing" tag are actively WIP.
        # Zero-schema-change signal — the dev tags a row `doing`
        # (via agent, MCP tool, or the drawer action once added) and it
        # shows up here. Absent tag → empty scope, not an error.
        tag_id = await _tag_id_for(svc, "doing")
        if tag_id is None:
            return []
        return list(
            await svc.find_items(
                ItemQuery(tag_ids=frozenset([tag_id]), done=False, limit=200),  # type: ignore[list-item]
                source=source,
            )
        )
    if scope == "snoozed":
        all_open = await svc.find_items(
            ItemQuery(done=False, include_snoozed=True, limit=2000), source=source
        )
        return [i for i in all_open if i.snoozed_until is not None]
    if scope == "recent":
        # 48h of updates — "what did I just touch". Ordered newest-first
        # already by the service; take top N.
        since = datetime.now(UTC) - timedelta(days=2)
        recent = await svc.find_items(
            ItemQuery(order_by="updated", order="desc", limit=100), source=source
        )
        return [
            i
            for i in recent
            if (i.updated_at if i.updated_at.tzinfo else i.updated_at.replace(tzinfo=UTC)) >= since
        ]
    if scope == "open":
        # Every open task, no matter how blocked or due-less. The broadest
        # "what have I got to do" scope; unlike `ready` it doesn't filter
        # by unblocked, unlike `today` it doesn't filter by due date.
        return list(
            await svc.find_items(
                ItemQuery(is_task=True, done=False, order_by="updated", order="desc", limit=500),
                source=source,
            )
        )
    if scope == "new":
        # Items created in the trailing 48h — "what showed up recently".
        since = datetime.now(UTC) - timedelta(days=2)
        fresh = await svc.find_items(
            ItemQuery(order_by="created", order="desc", limit=200), source=source
        )
        return [
            i
            for i in fresh
            if (i.created_at if i.created_at.tzinfo else i.created_at.replace(tzinfo=UTC)) >= since
        ]
    # default = today: overdue first, then due today
    buckets = await svc.today(source=source)
    return list(buckets.overdue) + list(buckets.due_today)


async def _console_scope_summaries(
    svc: WriteService,
    source: str | None,
    now: datetime,
    *,
    cache: SummaryCache,
) -> dict[str, dict[str, Any]]:
    """Per-scope {count, spark} for the KPI rail — one page-load cost.

    ``spark`` is a 7-slot list of item counts bucketed by ``updated_at`` day,
    oldest-first. If a scope is empty, ``spark`` is seven zeros — the SVG
    still renders a flat baseline, so the visual weight of the rail stays
    consistent whether the system is quiet or noisy.

    The 10 scope helpers run in PARALLEL via ``asyncio.gather`` (each is
    one DB round-trip). Result is cached for 30s per source-filter so a
    page reload doesn't re-fan the 10 queries.
    """
    cached = cache.get(source)
    mono = now.timestamp()
    if cached is not None and (mono - cached[0]) < _SUMMARY_TTL_SECS:
        return cached[1]

    async def _generic(sc: str) -> list[Item]:
        return await _console_scope_items(svc, sc, source=source, project_id=None, tag=None, q=None)

    # Per-render semaphore caps concurrent DB round-trips to
    # _CONSOLE_FANOUT_CONCURRENCY so a burst of console renders can't
    # exhaust the shared Postgres pool. Each task awaits the sem inside
    # _bounded before hitting the service.
    sem = asyncio.Semaphore(_CONSOLE_FANOUT_CONCURRENCY)

    async def _bounded(coro: Coroutine[Any, Any, T]) -> T:
        async with sem:
            return await coro

    today_task = asyncio.create_task(_bounded(svc.today(source=source)))
    doing_t = asyncio.create_task(_bounded(_generic("doing")))
    snoozed_t = asyncio.create_task(_bounded(_generic("snoozed")))
    recent_t = asyncio.create_task(_bounded(_generic("recent")))
    open_t = asyncio.create_task(_bounded(_generic("open")))
    new_t = asyncio.create_task(_bounded(_generic("new")))
    ready_t = asyncio.create_task(_bounded(svc.ready_to_work(limit=500, source=source)))
    inbox_t = asyncio.create_task(_bounded(svc.inbox(source=source)))
    stale_t = asyncio.create_task(_bounded(svc.stale_open_tasks(14, limit=500, source=source)))
    assigned_t = (
        asyncio.create_task(_bounded(svc.find_assigned_to_me(source=source)))
        if isinstance(svc, AggregatorService)
        else None
    )

    buckets = await today_task
    per_scope_items: dict[str, list[Item]] = {
        "today": list(buckets.overdue) + list(buckets.due_today),
        "doing": await doing_t,
        "ready": list(await ready_t),
        "inbox": list(await inbox_t),
        "open": await open_t,
        "new": await new_t,
        "snoozed": await snoozed_t,
        "stale": list(await stale_t),
        "recent": await recent_t,
        "assigned": list(await assigned_t) if assigned_t is not None else [],
    }
    result = {
        k: {"count": len(v), "spark": _spark_bins(v, now)} for k, v in per_scope_items.items()
    }
    cache[source] = (mono, result)
    return result


__all__ = [
    "SummaryCache",
    "_console_scope_items",
    "_console_scope_summaries",
    "_rank_score",
    "_spark_bins",
]
