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
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.clock import LocalDay
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.relationships import (
    Graph,
    ItemRelationships,
    Node,
    Progress,
    item_relationships,
)
from notesmcp.core.search_query import choices_hint, parse_search_query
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

# Live item rows (shared: callers must not mutate them), dependency edges, and their graph.
RelationshipSnapshot = tuple[list[dict[str, Any]], list[tuple[str, str]], Graph]


class ViewsCollaborator:
    """Composes the read/briefing views the routes and MCP tools consume."""

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        local_day: LocalDay,
        sync: SyncCollaborator,
        list_sources: Callable[[], Awaitable[list[SourceCard]]],
        source_names: Callable[[], Iterable[str]] = lambda: (),
    ) -> None:
        self._cache = cache
        self._day = local_day
        self._clock = local_day.clock
        self._sync = sync
        self._list_sources = list_sources
        self._source_names = source_names
        self._snapshot: tuple[int, RelationshipSnapshot] | None = None
        self._snapshot_build = asyncio.Lock()  # one rebuild at a time; the others reuse it

    async def find_items(
        self, query: ItemQuery | None = None, *, source: str | None = None
    ) -> list[Item]:
        q = query or ItemQuery()
        rows = await self._cache.find_item_rows(source=source, **q.row_filters())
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
        tagged = await self._items_with_tags([rows[i] for i in ids if i in rows])
        return tagged

    async def summarize(
        self, dimensions: list[str], *, source: str | None = None, is_task: bool | None = None
    ) -> list[dict[str, Any]]:
        day = self._day
        return await self._cache.count_grouped(
            dimensions,
            day_start=day.start_of(day.today()),
            zone=day.zone_name,
            source=source,
            is_task=is_task,
        )

    async def find_item_by_external(self, source: str, external_id: str) -> Item | None:
        """The local item for a provider id (``acme/web#501``, a Notion page id, ...)."""
        row = await self._cache.get_item_by_external(source=source, external_id=external_id)
        return None if row is None else (await self._items_with_tags([row]))[0]

    async def item_history(
        self, item_id: ItemId, *, limit: int = 50, before_id: int | None = None
    ) -> list[dict[str, Any]]:
        """Change-log entries for one item, newest first; below ``before_id`` when given."""
        if await self._cache.get_item_row(str(item_id)) is None:
            raise NotFoundError(f"item not found: {item_id}")
        return await self._cache.list_item_changes(str(item_id), limit=limit, before_id=before_id)

    async def stats(self, *, source: str | None = None, days: int = 14) -> dict[str, Any]:
        """Counts by source and project plus created/done per day, all computed in SQL."""
        since = self._clock() - timedelta(days=days)
        by_source = await self._cache.count_by("source", source=source)
        by_project = await self._cache.count_by("project_id", source=source)
        return {
            "total": await self._cache.count_items(source=source, include_archived=False),
            "by_source": {k: asdict(v) for k, v in by_source.items()},
            "by_project": {k: asdict(v) for k, v in by_project.items()},
            "created_per_day": await self._cache.count_by_day(
                "created_at", since=since, zone=self._day.zone_name, source=source
            ),
            "done_per_day": await self._cache.count_by_day(
                "done_at", since=since, zone=self._day.zone_name, source=source
            ),
            "done_unreviewed": await self._cache.count_unreviewed_completions(since),
        }

    async def resolve_titles(self, titles: Iterable[str]) -> dict[str, list[str]]:
        """Wikilink resolution: ``normalize_title(title)`` -> matching item ids."""
        wanted = list(titles)
        by_stored = await self._cache.find_item_ids_by_title(wanted)
        return {normalize_title(t): by_stored.get(t.casefold(), []) for t in wanted}

    async def relationship_graph(self) -> Graph:
        return (await self.relationship_snapshot())[2]

    async def relationship_snapshot(self) -> RelationshipSnapshot:
        """The live item rows, the dependency edges and the graph built from both.

        Rebuilt only when the database changed since the last build: reading and indexing every
        live item is most of the cost of the Today, Tasks, item and graph views.
        """
        stamp = await self._cache.get_change_stamp()
        if self._snapshot is not None and self._snapshot[0] == stamp:
            return self._snapshot[1]
        async with self._snapshot_build:
            stamp = await self._cache.get_change_stamp()
            if self._snapshot is not None and self._snapshot[0] == stamp:
                return self._snapshot[1]
            return await self._build_snapshot(stamp)

    async def _build_snapshot(self, stamp: int) -> RelationshipSnapshot:
        rows, edges = await self._cache.list_relationship_rows()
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
        snapshot = (rows, edges, Graph.build(nodes, edges))
        self._snapshot = (stamp, snapshot)
        return snapshot

    async def link_pairs(self) -> list[tuple[str, str]]:
        return await self._cache.list_link_pairs()

    async def item_relationships(
        self, item_id: ItemId, *, graph: Graph | None = None
    ) -> ItemRelationships:
        """Relationships of one item; pass an already-built ``graph`` to skip rebuilding it."""
        graph = graph or await self.relationship_graph()
        if str(item_id) not in graph.nodes:
            # Archived items are left out of the graph but still exist: they have no relationships.
            row = await self._cache.get_item_row(str(item_id))
            if row is None:
                raise NotFoundError(f"item not found: {item_id}")
            return ItemRelationships(
                item=Node(
                    id=str(row["id"]),
                    title=str(row["title"]),
                    done=bool(row["done"]),
                    source=str(row["source"]),
                ),
                ancestors=(),
                children=(),
                progress=Progress(done=0, total=0, overdue=0),
                waits_on=(),
                holds_up=(),
                root_blockers=(),
            )
        return item_relationships(graph, str(item_id), now=self._clock())

    async def find_assigned_to_me(
        self, *, source: str | None = None, limit: int = NO_LIMIT
    ) -> list[Item]:
        rows = await self._cache.find_item_rows(source=source, assigned_to_me=True, limit=limit)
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
        names = await self._cache.get_tag_names_for_items([str(item_id)])
        tag_names = tuple(sorted(names.get(str(item_id), [])))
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

    def _check_source(self, name: str) -> None:
        """``source:x`` must name an enabled source, so a typo is an error and not zero results."""
        known = frozenset(self._source_names())
        if name not in known:
            raise ValidationError(
                field="query",
                reason=f"source:{name} is not an enabled source. {choices_hint(name, known)}",
            )

    def _resolve_search(
        self, text: str, source: str | None, filters: ItemQuery | None
    ) -> tuple[str, str | None, ItemQuery | None]:
        """Apply the shared query syntax: ``is:open #tag project:X`` become SQL filters.

        Every entry point (MCP search, console, command palette) goes through here, so the same
        query returns the same items everywhere.
        """
        parsed = parse_search_query(text)
        if parsed.source is not None:
            self._check_source(parsed.source)
        if not parsed.has_filters:
            return text, source, filters
        syntax = parsed.to_filters(self._day, stale_days=_STALE_DAYS)
        merged = syntax.merge(filters) if filters is not None else syntax
        return parsed.text, source or parsed.source, merged

    async def search(
        self,
        text: str,
        limit: int = 50,
        *,
        offset: int = 0,
        source: str | None = None,
        filters: ItemQuery | None = None,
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
        filters: ItemQuery | None = None,
    ) -> list[SearchHit]:
        text, source, filters = self._resolve_search(text, source, filters)
        pairs = await self._cache.search_items_with_snippets(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        tagged = await self._items_with_tags([row for row, _ in pairs])
        return [
            SearchHit(item=item, snippet=snip)
            for item, (_, snip) in zip(tagged, pairs, strict=True)
        ]

    async def review(self, since: datetime) -> ReviewBuckets:
        # Each bucket is its own bounded SQL query instead of one 10k-row scan filtered in Python;
        # the totals are counted in SQL so they stay exact past the cap.
        filters: dict[str, dict[str, Any]] = {
            "created": {"created_after": since},
            "completed": {"done": True, "done_after": since},
            "still_open": {"is_task": True, "done": False},
            "stale": {"is_task": True, "done": False, "updated_before": since},
        }
        order: dict[str, dict[str, Any]] = {
            "created": {"order_by": "created"},
            "stale": {"order_by": "updated", "order": "asc"},
        }
        rows = {
            name: await self._cache.find_item_rows(
                **f, **order.get(name, {}), limit=REVIEW_BUCKET_LIMIT
            )
            for name, f in filters.items()
        }
        totals = {name: await self._cache.count_item_rows(**f) for name, f in filters.items()}
        return ReviewBuckets(
            created=tuple(row_to_item(r) for r in rows["created"]),
            completed=tuple(row_to_item(r) for r in rows["completed"]),
            still_open=tuple(row_to_item(r) for r in rows["still_open"]),
            stale=tuple(row_to_item(r) for r in rows["stale"]),
            totals=totals,
        )

    def _overdue_query(self, *, limit: int = NO_LIMIT) -> ItemQuery:
        start = self._day.start_of(self._day.today())
        return ItemQuery(
            is_task=True, done=False, due_before=start, order_by="due", order="asc", limit=limit
        )

    def _due_today_query(self, *, limit: int = NO_LIMIT) -> ItemQuery:
        today = self._day.today()
        return ItemQuery(
            is_task=True,
            done=False,
            due_after=self._day.start_of(today),
            due_before=self._day.start_of(today + timedelta(days=1)),
            order_by="due",
            order="asc",
            limit=limit,
        )

    async def today(
        self,
        *,
        source: str | None = None,
        limit: int = NO_LIMIT,
        overdue_limit: int | None = None,
        snoozed_limit: int = NO_LIMIT,
        done_limit: int = NO_LIMIT,
    ) -> TodayBuckets:
        """The day's buckets; ``limit`` caps the overdue and due-today lists (nothing else).

        ``overdue_limit`` caps only the overdue list, for a page that counts the rest in SQL;
        ``snoozed_limit`` and ``done_limit`` keep the most recently updated of those buckets.
        """
        today = self._day.today()
        start = self._day.start_of(today)
        tomorrow = self._day.start_of(today + timedelta(days=1))
        yesterday = self._day.start_of(today - timedelta(days=1))
        overdue = await self.find_items(
            self._overdue_query(limit=limit if overdue_limit is None else overdue_limit),
            source=source,
        )
        due_today = await self.find_items(self._due_today_query(limit=limit), source=source)
        snoozed_waking_today = await self.find_items(
            ItemQuery(include_snoozed=True, snoozed_between=(start, tomorrow), limit=snoozed_limit),
            source=source,
        )
        recently_done = await self.find_items(
            ItemQuery(is_task=True, done=True, done_after=yesterday, limit=done_limit),
            source=source,
        )
        planned_today = await self._planned_today(
            today.isoformat(),
            skip={str(i.id) for i in (*overdue, *due_today)},
            source=source,
        )
        return TodayBuckets(
            overdue=tuple(overdue),
            due_today=tuple(due_today),
            snoozed_waking_today=tuple(snoozed_waking_today),
            recently_done=tuple(recently_done),
            planned_today=tuple(planned_today),
        )

    async def _planned_today(
        self, today_iso: str, *, skip: set[str], source: str | None
    ) -> list[Item]:
        """Open, awake tasks planned for today or an earlier day, not already due or overdue."""
        plans = await self._cache.get_plans(up_to=today_iso)
        ids = [item_id for item_id in plans if item_id not in skip]
        if not ids:
            return []
        now = self._clock()
        rows = await self._cache.get_item_rows_by_ids(ids)
        return [
            row_to_item(r)
            for r in rows
            if r["is_task"]
            and not r["done"]
            and not r["archived"]
            and (source is None or r["source"] == source)
            and not ((until := iso_to_dt(r["snoozed_until"])) and until > now)
        ]

    async def inbox(self, *, limit: int = 500, source: str | None = None) -> list[Item]:
        return await self.find_items(ItemQuery(no_project=True, limit=limit), source=source)

    async def stale_open_tasks(
        self, min_age_days: int, limit: int = 50, *, source: str | None = None
    ) -> list[Item]:
        if min_age_days < 1:
            raise ValidationError(field="min_age_days", reason="must be >= 1")
        if limit < 1:
            raise ValidationError(field="limit", reason="must be >= 1")
        cutoff = self._clock() - timedelta(days=min_age_days)
        return await self.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                updated_before=cutoff,
                order_by="updated",
                order="asc",
                limit=limit,
            ),
            source=source,
        )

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
        latest = await self._cache.get_latest_changes_by_ids([str(e.item_id) for e in events])
        return [
            replace(e, actor=str(latest[str(e.item_id)]["actor_label"]))
            if str(e.item_id) in latest
            else e
            for e in events
        ]

    async def _agent_context_totals(self) -> dict[str, int]:
        """Full size of each briefing bucket before de-duplication and caps."""
        cutoff = self._clock() - timedelta(days=AGENT_CONTEXT_STALE_MIN_AGE_DAYS)
        return {
            "overdue": await self._cache.count_item_rows(**self._overdue_query().row_filters()),
            "due_today": await self._cache.count_item_rows(**self._due_today_query().row_filters()),
            "inbox": await self._cache.count_item_rows(**ItemQuery(no_project=True).row_filters()),
            "assigned_to_me": await self._cache.count_item_rows(assigned_to_me=True),
            "stale": await self._cache.count_item_rows(
                **ItemQuery(is_task=True, done=False, updated_before=cutoff).row_filters()
            ),
        }

    async def agent_context(self, *, limit: int | None = None) -> AgentContext:
        """Compose a single LLM-friendly briefing across all sources.

        Dedup priority order: overdue > due_today > assigned_to_me > inbox > stale.
        An item that satisfies multiple buckets appears only in the highest-priority one.
        Returns partial=True if any sub-query failed; the affected bucket is empty. ``limit``
        caps every list bucket (default: the per-bucket caps); ``counts`` are always the full
        bucket sizes before de-duplication and caps.
        """
        # On-access freshness trigger — non-blocking. The briefing reflects
        # whatever is currently cached; freshly-scheduled syncs land on the
        # next call. Failures here must not crash the briefing.
        try:
            await self._sync.kick_stale_syncs()
        except Exception:
            logger.warning("agent_context_kick_failed", exc_info=True)

        def cap(default: int) -> int:
            return default if limit is None else limit

        # Each bucket loads its own cap plus what the buckets before it can claim first, which is
        # all de-duplication can ever take from it; the full sizes are counted in SQL below.
        primary = cap(AGENT_CONTEXT_PRIMARY_CAP)
        inbox_rows = cap(AGENT_CONTEXT_INBOX_CAP) + 3 * primary
        stale_rows = cap(AGENT_CONTEXT_STALE_CAP) + 3 * primary + cap(AGENT_CONTEXT_INBOX_CAP)
        sub_labels = ("today", "inbox", "assigned_to_me", "stale_open_tasks", "list_sources")
        raw = await asyncio.gather(
            self.today(
                limit=primary,
                snoozed_limit=NO_LIMIT if limit is None else limit,
                done_limit=cap(AGENT_CONTEXT_RECENTLY_DONE_CAP),
            ),
            self.inbox(limit=inbox_rows),
            self.find_assigned_to_me(source=None, limit=3 * primary),
            self.stale_open_tasks(min_age_days=AGENT_CONTEXT_STALE_MIN_AGE_DAYS, limit=stale_rows),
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

        overdue = take(by_due_asc(today_buckets.overdue), cap(AGENT_CONTEXT_PRIMARY_CAP))
        due_today = take(by_due_asc(today_buckets.due_today), cap(AGENT_CONTEXT_PRIMARY_CAP))
        assigned_to_me = take(newest_first(assigned_items), cap(AGENT_CONTEXT_PRIMARY_CAP))
        # inbox and stale: preserve the order returned by the underlying call.
        inbox_dedup = take(inbox_items, cap(AGENT_CONTEXT_INBOX_CAP))
        stale = take(stale_items, cap(AGENT_CONTEXT_STALE_CAP))

        # Reference lists — overlap with the above by design.
        recently_done = tuple(
            newest_first(today_buckets.recently_done)[: cap(AGENT_CONTEXT_RECENTLY_DONE_CAP)]
        )
        snoozed_waking_today = tuple(today_buckets.snoozed_waking_today)
        try:
            totals = await self._agent_context_totals()
        except Exception:
            logger.warning("agent_context_counts_failed", exc_info=True)
            partial = True
            totals = {
                "overdue": len(overdue),
                "due_today": len(due_today),
                "inbox": len(inbox_dedup),
                "assigned_to_me": len(assigned_to_me),
                "stale": len(stale),
            }

        sources_healthy = sum(1 for c in source_cards if c.health == "green")
        sources_unconfigured = sum(1 for c in source_cards if c.unconfigured)
        sources_amber = sum(1 for c in source_cards if c.health == "amber")
        sources_red = sum(1 for c in source_cards if c.health == "red")
        sources_grey = sum(1 for c in source_cards if c.health == "grey")

        counts = AgentContextCounts(
            overdue=totals["overdue"],
            due_today=totals["due_today"],
            inbox=totals["inbox"],
            assigned_to_me=totals["assigned_to_me"],
            stale=totals["stale"],
            sources_healthy=sources_healthy,
            sources_amber=sources_amber,
            sources_red=sources_red,
            sources_grey=sources_grey,
            sources_unconfigured=sources_unconfigured,
        )

        return AgentContext(
            generated_at=self._clock().isoformat(),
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
