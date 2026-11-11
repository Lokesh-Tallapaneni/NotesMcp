"""Read views over the unified cache — find_items / today / inbox / agent_context / …"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._row import (
    iso_to_dt,
    replace_tag_ids,
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.aggregator.provider import SourceCard
from notesmcp.cache.unified import NO_LIMIT, SearchFilters
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.relationships import Graph, ItemRelationships, Node, item_relationships
from notesmcp.core.search_query import parse_search_query
from notesmcp.core.views import (
    ActivityEvent,
    ItemView,
    ReviewBuckets,
    SearchHit,
    TodayBuckets,
    classify_activity,
)
from notesmcp.core.wikilinks import normalize_title

if TYPE_CHECKING:
    from notesmcp.aggregator.sync import SyncCollaborator
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]

# Caps on agent_context() bucket sizes — keeps the briefing payload bounded.
AGENT_CONTEXT_PRIMARY_CAP = 50
AGENT_CONTEXT_INBOX_CAP = 25
AGENT_CONTEXT_STALE_CAP = 25
AGENT_CONTEXT_RECENTLY_DONE_CAP = 10
AGENT_CONTEXT_STALE_MIN_AGE_DAYS = 14


@dataclass(frozen=True, slots=True)
class AgentContextCounts:
    overdue: int
    due_today: int
    inbox: int
    assigned_to_me: int
    stale: int
    sources_healthy: int
    sources_amber: int
    sources_red: int
    sources_grey: int
    sources_unconfigured: int = 0


@dataclass(frozen=True, slots=True)
class AgentContext:
    """One-shot briefing across overdue / due-today / assigned / inbox / stale + source health."""

    generated_at: str
    overdue: tuple[Item, ...]
    due_today: tuple[Item, ...]
    snoozed_waking_today: tuple[Item, ...]
    recently_done: tuple[Item, ...]
    inbox: tuple[Item, ...]
    assigned_to_me: tuple[Item, ...]
    stale: tuple[Item, ...]
    sources: tuple[SourceCard, ...]
    counts: AgentContextCounts
    partial: bool = False


REVIEW_BUCKET_LIMIT = 1000
_STALE_DAYS = 14


class ViewsCollaborator:
    """Composes the read/briefing views the routes and MCP tools consume."""

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        clock: Clock,
        sync: SyncCollaborator,
        list_sources: Callable[[], Awaitable[list[SourceCard]]],
    ) -> None:
        self._cache = cache
        self._clock = clock
        self._sync = sync
        self._list_sources = list_sources

    async def find_items(
        self, query: ItemQuery | None = None, *, source: str | None = None
    ) -> list[Item]:
        q = query or ItemQuery()
        rows = await self._cache.find_item_rows(
            source=source,
            is_task=q.is_task,
            done=q.done,
            due_before=q.due_before,
            due_after=q.due_after,
            include_snoozed=q.include_snoozed,
            include_archived=q.include_archived,
            project_id=q.project_id,
            tag_ids=frozenset(q.tag_ids) if q.tag_ids else None,
            ready_only=q.ready_only,
            no_project=q.no_project,
            snoozed_between=q.snoozed_between,
            done_after=q.done_after,
            assigned_to_me=q.assigned_to_me,
            updated_before=q.updated_before,
            created_after=q.created_after,
            has_due=q.has_due,
            after=q.after,
            order_by=q.order_by,
            order=q.order,
            limit=q.limit,
            offset=q.offset,
        )
        return await self._items_with_tags(rows)

    async def _items_with_tags(self, rows: list[dict[str, Any]]) -> list[Item]:
        tags_by_item = await self._cache.get_tag_ids_for_items([str(r["id"]) for r in rows])
        return [
            replace_tag_ids(
                row_to_item(r),
                frozenset(TagId(t) for t in tags_by_item.get(str(r["id"]), frozenset())),
            )
            for r in rows
        ]

    async def items_by_ids(self, ids: list[str]) -> list[Item]:
        """Items for ``ids`` in the order given; unknown ids are skipped."""
        rows = {str(r["id"]): r for r in await self._cache.get_item_rows_by_ids(ids)}
        return [row_to_item(rows[i]) for i in ids if i in rows]

    async def summarize(
        self, dimensions: list[str], *, source: str | None = None, is_task: bool | None = None
    ) -> list[dict[str, Any]]:
        try:
            return await self._cache.summarize(dimensions, source=source, is_task=is_task)
        except ValueError as exc:
            raise ValidationError(field="group_by", reason=str(exc)) from exc

    async def find_item_by_external(self, source: str, external_id: str) -> Item | None:
        """The local item for a provider id (``acme/web#501``, a Notion page id, ...)."""
        row = await self._cache.get_item_by_external(source=source, external_id=external_id)
        return None if row is None else row_to_item(row)

    async def item_history(self, item_id: ItemId, *, limit: int = 50) -> list[dict[str, Any]]:
        """Change-log entries for one item, newest first."""
        if await self._cache.get_item_row(str(item_id)) is None:
            raise NotFoundError(f"item not found: {item_id}")
        return await self._cache.list_item_changes(str(item_id), limit=limit)

    async def stats(self, *, source: str | None = None, days: int = 14) -> dict[str, Any]:
        """Counts by source and project plus created/done per day, all computed in SQL."""
        since = self._clock() - timedelta(days=days)
        by_source = await self._cache.tally_by("source", source=source)
        by_project = await self._cache.tally_by("project_id", source=source)
        return {
            "total": await self._cache.count_items(source=source, include_archived=False),
            "by_source": {k: asdict(v) for k, v in by_source.items()},
            "by_project": {k: asdict(v) for k, v in by_project.items()},
            "created_per_day": await self._cache.daily_counts(
                "created_at", since=since, source=source
            ),
            "done_per_day": await self._cache.daily_counts("done_at", since=since, source=source),
        }

    async def resolve_titles(self, titles: Iterable[str]) -> dict[str, list[str]]:
        """Wikilink resolution: ``normalize_title(title)`` -> matching item ids."""
        wanted = list(titles)
        by_stored = await self._cache.find_item_ids_by_title(wanted)
        return {normalize_title(t): by_stored.get(t.casefold(), []) for t in wanted}

    async def relationship_graph(self) -> Graph:
        rows, edges = await self._cache.load_relationship_rows()
        nodes = [
            Node(
                id=str(r["id"]),
                title=str(r["title"]),
                done=bool(r["done"]),
                due_at=iso_to_dt(r["due_at"]),
                parent_id=str(r["parent_item_id"]) if r["parent_item_id"] else None,
                source=str(r["source"]),
                external_url=str(r["external_url"]) if r["external_url"] else None,
                is_placeholder=bool(r["is_placeholder"]),
            )
            for r in rows
        ]
        return Graph.build(nodes, edges)

    async def link_pairs(self) -> list[tuple[str, str]]:
        return await self._cache.load_link_pairs()

    async def item_relationships(self, item_id: ItemId) -> ItemRelationships:
        graph = await self.relationship_graph()
        if str(item_id) not in graph.nodes:
            raise NotFoundError(f"item not found: {item_id}")
        return item_relationships(graph, str(item_id), now=self._clock())

    async def find_assigned_to_me(self, *, source: str | None = None) -> list[Item]:
        rows = await self._cache.find_item_rows(source=source, assigned_to_me=True, limit=NO_LIMIT)
        return await self._items_with_tags(rows)

    async def get_item(self, item_id: ItemId) -> ItemView:
        row = await self._cache.get_item_row(str(item_id))
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        item = row_to_item(row)
        project_name: str | None = None
        if item.project_id is not None:
            proj = await self._cache.get_project_row(str(item.project_id))
            project_name = proj["name"] if proj else None
        tag_id_list = await self._cache.get_item_tag_ids(str(item_id))
        all_tags = await self._cache.list_tag_rows()
        tags_by_id = {t["id"]: t["name"] for t in all_tags}
        tag_names = tuple(sorted(tags_by_id[tid] for tid in tag_id_list if tid in tags_by_id))
        blockers = tuple(ItemId(b) for b in await self._cache.list_blockers(item_id=str(item_id)))
        blocked_by = tuple(
            ItemId(b) for b in await self._cache.list_blocked_by(item_id=str(item_id))
        )
        item_with_tags = replace_tag_ids(item, frozenset(TagId(t) for t in tag_id_list))
        return ItemView(
            item=item_with_tags,
            project_name=project_name,
            tag_names=tag_names,
            blockers=blockers,
            blocked_by=blocked_by,
        )

    async def list_projects(
        self, *, include_archived: bool = False, source: str | None = None
    ) -> list[Project]:
        rows = await self._cache.list_project_rows(source=source)
        projects = [row_to_project(r) for r in rows]
        if not include_archived:
            projects = [p for p in projects if not p.archived]
        return projects

    async def list_tags(self) -> list[Tag]:
        rows = await self._cache.list_tag_rows()
        return [row_to_tag(r) for r in rows]

    def _resolve_search(
        self, text: str, source: str | None, filters: SearchFilters | None
    ) -> tuple[str, str | None, SearchFilters | None]:
        """Apply the shared query syntax: ``is:open #tag project:X`` become SQL filters.

        Every entry point (MCP search, console, command palette) goes through here, so the same
        query returns the same items everywhere.
        """
        parsed = parse_search_query(text)
        if not parsed.has_filters:
            return text, source, filters
        now = self._clock()
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        due = parsed.due
        syntax = SearchFilters(
            project_name=parsed.project,
            tags=(*parsed.tags, *(("doing",) if "doing" in parsed.flags else ())),
            done=True if "done" in parsed.flags else False if "open" in parsed.flags else None,
            is_task=True if "task" in parsed.flags else False if "note" in parsed.flags else None,
            blocked="blocked" in parsed.flags,
            assigned_to_me=True if (parsed.assignee or "").lower() == "me" else None,
            assignee=None if (parsed.assignee or "me").lower() == "me" else parsed.assignee,
            item_type=parsed.type,
            state=parsed.state,
            overdue_before=now if "overdue" in parsed.flags or due == "overdue" else None,
            due_from=day if due in {"today", "week"} else None,
            due_until=day + timedelta(days=1 if due == "today" else 7)
            if due in {"today", "week"}
            else None,
            no_due=due == "none",
            snoozed_after=now if "snoozed" in parsed.flags else None,
        )
        if "stale" in parsed.flags:
            syntax = syntax.merge(
                SearchFilters(
                    is_task=True, done=False, updated_before=now - timedelta(days=_STALE_DAYS)
                )
            )
        merged = syntax.merge(filters) if filters is not None else syntax
        return parsed.text, source or parsed.source, merged

    async def search(
        self,
        text: str,
        limit: int = 50,
        *,
        offset: int = 0,
        source: str | None = None,
        filters: SearchFilters | None = None,
    ) -> list[Item]:
        text, source, filters = self._resolve_search(text, source, filters)
        rows = await self._cache.search_item_rows(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        return await self._items_with_tags(rows)

    async def search_with_snippets(
        self,
        text: str,
        limit: int = 50,
        *,
        offset: int = 0,
        source: str | None = None,
        filters: SearchFilters | None = None,
    ) -> list[SearchHit]:
        text, source, filters = self._resolve_search(text, source, filters)
        pairs = await self._cache.search_items_with_snippets(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        return [SearchHit(item=row_to_item(r), snippet=snip) for r, snip in pairs]

    async def review(self, since: datetime) -> ReviewBuckets:
        # Each bucket is its own bounded SQL query instead of one 10k-row scan filtered in Python.
        created = await self._cache.find_item_rows(
            created_after=since, order_by="created", limit=REVIEW_BUCKET_LIMIT
        )
        completed = await self._cache.find_item_rows(
            done=True, done_after=since, limit=REVIEW_BUCKET_LIMIT
        )
        still_open = await self._cache.find_item_rows(
            is_task=True, done=False, limit=REVIEW_BUCKET_LIMIT
        )
        stale = await self._cache.find_item_rows(
            is_task=True,
            done=False,
            updated_before=since,
            order_by="updated",
            order="asc",
            limit=REVIEW_BUCKET_LIMIT,
        )
        return ReviewBuckets(
            created=tuple(row_to_item(r) for r in created),
            completed=tuple(row_to_item(r) for r in completed),
            still_open=tuple(row_to_item(r) for r in still_open),
            stale=tuple(row_to_item(r) for r in stale),
        )

    async def today(self, *, source: str | None = None) -> TodayBuckets:
        now = self._clock()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow = start + timedelta(days=1)
        yesterday = start - timedelta(days=1)
        overdue = await self.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                due_before=start,
                order_by="due",
                order="asc",
                limit=NO_LIMIT,
            ),
            source=source,
        )
        due_today = await self.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                due_after=start,
                due_before=tomorrow,
                order_by="due",
                order="asc",
                limit=NO_LIMIT,
            ),
            source=source,
        )
        snoozed_waking_today = await self.find_items(
            ItemQuery(include_snoozed=True, snoozed_between=(start, tomorrow), limit=NO_LIMIT),
            source=source,
        )
        recently_done = await self.find_items(
            ItemQuery(is_task=True, done=True, done_after=yesterday, limit=NO_LIMIT),
            source=source,
        )
        return TodayBuckets(
            overdue=tuple(overdue),
            due_today=tuple(due_today),
            snoozed_waking_today=tuple(snoozed_waking_today),
            recently_done=tuple(recently_done),
        )

    async def inbox(self, *, limit: int = 500, source: str | None = None) -> list[Item]:
        return await self.find_items(ItemQuery(no_project=True, limit=limit), source=source)

    async def ready_to_work(self, limit: int = 50, *, source: str | None = None) -> list[Item]:
        return await self.find_items(
            ItemQuery(is_task=True, done=False, ready_only=True, limit=limit),
            source=source,
        )

    async def stale_open_tasks(
        self, min_age_days: int, limit: int = 50, *, source: str | None = None
    ) -> list[Item]:
        if min_age_days < 1:
            raise ValidationError(field="min_age_days", reason="must be >= 1")
        if limit < 1:
            raise ValidationError(field="limit", reason="must be >= 1")
        cutoff = self._clock() - timedelta(days=min_age_days)
        rows = await self.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                order_by="updated",
                order="asc",
                limit=limit * 5,
            ),
            source=source,
        )
        return [it for it in rows if it.updated_at < cutoff][:limit]

    async def recent_activity(
        self, limit: int = 10, *, source: str | None = None
    ) -> list[ActivityEvent]:
        rows = await self.find_items(
            ItemQuery(
                order_by="updated",
                order="desc",
                limit=max(limit * 3, 30),
                include_archived=True,
                include_snoozed=True,
            ),
            source=source,
        )
        events: list[ActivityEvent] = []
        for it in rows:
            kind, when = classify_activity(it)
            events.append(ActivityEvent(kind=kind, item_id=it.id, title=it.title, occurred_at=when))
        events.sort(key=lambda e: e.occurred_at, reverse=True)
        events = events[:limit]
        latest = await self._cache.latest_changes([str(e.item_id) for e in events])
        return [
            replace(e, actor=str(latest[str(e.item_id)]["actor_label"]))
            if str(e.item_id) in latest
            else e
            for e in events
        ]

    async def agent_context(self) -> AgentContext:
        """Compose a single LLM-friendly briefing across all sources.

        Dedup priority order: overdue > due_today > assigned_to_me > inbox > stale.
        An item that satisfies multiple buckets appears only in the highest-priority one.
        Returns partial=True if any sub-query failed; the affected bucket is empty.
        """
        # On-access freshness trigger — non-blocking. The briefing reflects
        # whatever is currently cached; freshly-scheduled syncs land on the
        # next call. Failures here must not crash the briefing.
        try:
            await self._sync.kick_stale_syncs()
        except Exception:
            logger.warning("agent_context_kick_failed", exc_info=True)
        sub_labels = ("today", "inbox", "assigned_to_me", "stale_open_tasks", "list_sources")
        raw = await asyncio.gather(
            self.today(),
            self.inbox(),
            self.find_assigned_to_me(source=None),
            self.stale_open_tasks(min_age_days=AGENT_CONTEXT_STALE_MIN_AGE_DAYS),
            self._list_sources(),
            return_exceptions=True,
        )
        partial = False
        for label, result in zip(sub_labels, raw, strict=True):
            if isinstance(result, BaseException):
                partial = True
                logger.warning(
                    "agent_context_subcall_failed",
                    extra={"sub_call": label, "exc_class": type(result).__name__},
                )

        today_buckets = (
            raw[0]
            if not isinstance(raw[0], BaseException)
            else TodayBuckets(overdue=(), due_today=(), snoozed_waking_today=(), recently_done=())
        )
        inbox_items: list[Item] = [] if isinstance(raw[1], BaseException) else raw[1]
        assigned_items: list[Item] = [] if isinstance(raw[2], BaseException) else raw[2]
        stale_items: list[Item] = [] if isinstance(raw[3], BaseException) else raw[3]
        source_cards: list[SourceCard] = [] if isinstance(raw[4], BaseException) else raw[4]

        seen: set[ItemId] = set()

        def take(items: Iterable[Item], cap: int) -> tuple[Item, ...]:
            picked: list[Item] = []
            for it in items:
                if it.id in seen:
                    continue
                seen.add(it.id)
                picked.append(it)
                if len(picked) >= cap:
                    break
            return tuple(picked)

        # Cap by oldest-due-first for time-sensitive buckets so the most-overdue
        # / earliest-due items survive cap pressure rather than being dropped.
        far_future = datetime.max.replace(tzinfo=UTC)

        def by_due_asc(items: Iterable[Item]) -> list[Item]:
            return sorted(items, key=lambda i: i.due_at if i.due_at is not None else far_future)

        def newest_first(items: Iterable[Item]) -> list[Item]:
            return sorted(items, key=lambda i: i.updated_at, reverse=True)

        overdue = take(by_due_asc(today_buckets.overdue), AGENT_CONTEXT_PRIMARY_CAP)
        due_today = take(by_due_asc(today_buckets.due_today), AGENT_CONTEXT_PRIMARY_CAP)
        assigned_to_me = take(newest_first(assigned_items), AGENT_CONTEXT_PRIMARY_CAP)
        # inbox and stale: preserve the order returned by the underlying call.
        inbox_dedup = take(inbox_items, AGENT_CONTEXT_INBOX_CAP)
        stale = take(stale_items, AGENT_CONTEXT_STALE_CAP)

        # Reference lists — overlap with the above by design.
        recently_done = tuple(
            newest_first(today_buckets.recently_done)[:AGENT_CONTEXT_RECENTLY_DONE_CAP]
        )
        snoozed_waking_today = tuple(today_buckets.snoozed_waking_today)

        sources_healthy = sum(1 for c in source_cards if c.health == "green")
        sources_unconfigured = sum(1 for c in source_cards if c.unconfigured)
        sources_amber = sum(1 for c in source_cards if c.health == "amber")
        sources_red = sum(1 for c in source_cards if c.health == "red")
        sources_grey = sum(1 for c in source_cards if c.health == "grey")

        counts = AgentContextCounts(
            overdue=len(overdue),
            due_today=len(due_today),
            inbox=len(inbox_dedup),
            assigned_to_me=len(assigned_to_me),
            stale=len(stale),
            sources_healthy=sources_healthy,
            sources_amber=sources_amber,
            sources_red=sources_red,
            sources_grey=sources_grey,
            sources_unconfigured=sources_unconfigured,
        )

        return AgentContext(
            generated_at=datetime.now(UTC).isoformat(),
            overdue=overdue,
            due_today=due_today,
            snoozed_waking_today=snoozed_waking_today,
            recently_done=recently_done,
            inbox=inbox_dedup,
            assigned_to_me=assigned_to_me,
            stale=stale,
            sources=tuple(source_cards),
            counts=counts,
            partial=partial,
        )


__all__ = [
    "AGENT_CONTEXT_INBOX_CAP",
    "AGENT_CONTEXT_PRIMARY_CAP",
    "AGENT_CONTEXT_RECENTLY_DONE_CAP",
    "AGENT_CONTEXT_STALE_CAP",
    "AGENT_CONTEXT_STALE_MIN_AGE_DAYS",
    "AgentContext",
    "AgentContextCounts",
    "ViewsCollaborator",
]
