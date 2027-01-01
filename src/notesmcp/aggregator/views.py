"""Read views over the unified cache — find_items / today / inbox / review / …"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._row import (
    iso_to_dt,
    replace_tag_ids,
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.aggregator.caller_cache import CallerCache
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.clock import LocalDay
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.fence import Fence
from notesmcp.core.ids import ItemId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, SearchSort, Tag
from notesmcp.core.relationships import (
    Graph,
    ItemRelationships,
    Node,
    Progress,
    item_relationships,
)
from notesmcp.core.search_query import parse_search_query, unknown_filter_reason
from notesmcp.core.views import (
    BUCKET_ORDER,
    ActivityEvent,
    ItemView,
    ReviewBuckets,
    SearchHit,
    TodayBuckets,
    classify_activity,
)
from notesmcp.core.wikilinks import normalize_title
from notesmcp.registry import lookup

if TYPE_CHECKING:
    from notesmcp.aggregator.sync import SyncCollaborator
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)


REVIEW_BUCKET_LIMIT = 1000


def _bucket_order(bucket: str) -> dict[str, Any]:
    order_by, order = BUCKET_ORDER[bucket]
    return {"order_by": order_by, "order": order}


def _review_filters(since: datetime) -> dict[str, dict[str, Any]]:
    return {
        "created": {"created_after": since},
        "completed": {"done": True, "done_after": since},
        "still_open": {"is_task": True, "done": False},
        "stale": {"is_task": True, "done": False, "updated_before": since},
    }


# An open task untouched this many days is stale (search `stale:` and the agent briefing).
STALE_DAYS = 14

# Live item rows (shared: callers must not mutate them), dependency edges, and their graph.
RelationshipSnapshot = tuple[list[dict[str, Any]], list[tuple[str, str]], Graph]
_FENCED_SNAPSHOTS_KEPT = 8
# A word a spelling suggestion may offer: four or more letters or digits.
_WORD = re.compile(r"[^\W_]{4,}")


def _snapshot_of(rows: list[dict[str, Any]], edges: list[tuple[str, str]]) -> RelationshipSnapshot:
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
    return rows, edges, Graph.build(nodes, edges)


def _cut_to_fence(whole: RelationshipSnapshot, fence: Fence) -> RelationshipSnapshot:
    """The snapshot holding only the fence's items, and only edges with both ends inside."""
    rows = [r for r in whole[0] if fence.can_read(r["project_id"])]
    kept = {str(r["id"]) for r in rows}
    return _snapshot_of(rows, [(a, b) for a, b in whole[1] if a in kept and b in kept])


class ViewsCollaborator(CallerCache):
    """Composes the read/briefing views the routes and MCP tools consume."""

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        local_day: LocalDay,
        sync: SyncCollaborator,
        source_names: Callable[[], Iterable[str]] = lambda: (),
    ) -> None:
        self._base_cache = cache
        self._day = local_day
        self._clock = local_day.clock
        self._sync = sync
        self._source_names = source_names
        self._snapshot: tuple[int, RelationshipSnapshot] | None = None
        self._snapshot_build = asyncio.Lock()  # one rebuild at a time; the others reuse it
        self._fenced_snapshots: OrderedDict[tuple[int, Fence], RelationshipSnapshot] = OrderedDict()
        self._vocabularies: OrderedDict[tuple[int, Fence | None], frozenset[str]] = OrderedDict()

    async def title_vocabulary(self, *, rows: int) -> frozenset[str]:
        """The lower-cased words of the ``rows`` most recently updated visible titles.

        Kept until an item title changes (the change stamp moves), so a search that finds
        nothing does not read the titles again for its spelling suggestion.
        """
        key = (await self._base_cache.get_change_stamp(), self._cache._fence)
        words = self._vocabularies.get(key)
        if words is None:
            titles = await self._cache.list_item_titles(limit=rows)
            words = frozenset(w.lower() for title in titles for w in _WORD.findall(title))
            self._vocabularies[key] = words
            while len(self._vocabularies) > _FENCED_SNAPSHOTS_KEPT:
                self._vocabularies.popitem(last=False)
        else:
            self._vocabularies.move_to_end(key)
        return words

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
        self,
        dimensions: Sequence[str],
        *,
        source: str | None = None,
        is_task: bool | None = None,
        days: int | None = None,
    ) -> list[dict[str, Any]]:
        """Counts by ``dimensions``; ``days`` keeps the last that many calendar days, today
        included, of the grouped created or done day."""
        day = self._day
        today = day.today()
        return await self._cache.count_grouped(
            dimensions,
            day_start=day.start_of(today),
            zone=day.zone_name,
            source=source,
            is_task=is_task,
            since=None if days is None else day.start_of(today - timedelta(days=days - 1)),
        )

    async def find_item_by_external(self, source: str, external_id: str) -> Item | None:
        """The local item for a provider id (``acme/web#501``, a Notion page id, ...)."""
        row = await self._cache.get_item_by_external(source=source, external_id=external_id)
        return None if row is None else (await self._items_with_tags([row]))[0]

    async def stats(self, *, source: str | None = None, days: int = 14) -> dict[str, Any]:
        """Counts by source and project plus created/done per day, all computed in SQL."""
        since = self._clock() - timedelta(days=days)
        # Counted like find_items and Today: snoozed items and archived projects left out.
        by_source = await self._cache.count_by("source", source=source, visible_only=True)
        by_project = await self._cache.count_by("project_id", source=source, visible_only=True)
        return {
            "total": await self._cache.count_items(
                source=source, include_archived=False, visible_only=True
            ),
            "by_source": {k: asdict(v) for k, v in by_source.items()},
            "by_project": {k: asdict(v) for k, v in by_project.items()},
            "created_per_day": await self._cache.count_by_day(
                "created_at", since=since, zone=self._day.zone_name, source=source
            ),
            "done_per_day": await self._cache.count_by_day(
                "done_at", since=since, zone=self._day.zone_name, source=source
            ),
            "done_unreviewed": await self._cache.count_unreviewed_completions(since),
            "changes_this_week": await self._cache.count_changes_by_who_since(
                self._clock() - timedelta(days=7)
            ),
        }

    async def resolve_titles(self, titles: Iterable[str]) -> dict[str, list[str]]:
        """Wikilink resolution: ``normalize_title(title)`` -> matching item ids."""
        wanted = list(titles)
        by_stored = await self._cache.find_item_ids_by_title(wanted)
        return {normalize_title(t): by_stored.get(t.casefold(), []) for t in wanted}

    async def resolve_wikilinks(self, item_id: str, titles: Iterable[str]) -> dict[str, list[str]]:
        """``resolve_titles`` for the links of one item: one already connected opens its item."""
        connected = await self._cache.list_wikilink_targets(item_id)
        found = await self.resolve_titles(titles)
        return {key: [connected[key]["id"]] if key in connected else found[key] for key in found}

    async def relationship_graph(self) -> Graph:
        return (await self.relationship_snapshot())[2]

    async def relationship_snapshot(self) -> RelationshipSnapshot:
        """The live item rows, the dependency edges and the graph built from both.

        Rebuilt only when the database changed since the last build: reading and indexing every
        live item is most of the cost of the Today, Tasks, item and graph views. One snapshot of
        the whole server is shared; a fenced caller gets it cut down to its projects before any
        view counts or pages it.
        """
        stamp, whole = await self._whole_snapshot()
        fence = self._cache._fence
        if fence is None:
            return whole
        key = (stamp, fence)
        cut = self._fenced_snapshots.get(key)
        if cut is None:
            cut = _cut_to_fence(whole, fence)
            self._fenced_snapshots[key] = cut
            while len(self._fenced_snapshots) > _FENCED_SNAPSHOTS_KEPT:
                self._fenced_snapshots.popitem(last=False)
        else:
            self._fenced_snapshots.move_to_end(key)
        return cut

    async def _whole_snapshot(self) -> tuple[int, RelationshipSnapshot]:
        stamp = await self._base_cache.get_change_stamp()
        if self._snapshot is not None and self._snapshot[0] == stamp:
            return self._snapshot
        async with self._snapshot_build:
            stamp = await self._base_cache.get_change_stamp()
            if self._snapshot is None or self._snapshot[0] != stamp:
                rows, edges = await self._base_cache.list_relationship_rows()
                self._snapshot = (stamp, _snapshot_of(rows, edges))
            return self._snapshot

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
        item_with_tags = replace_tag_ids(item, frozenset(TagId(t) for t in tag_id_list))
        return ItemView(
            item=item_with_tags,
            project_name=project_name,
            tag_names=tag_names,
            blockers=blockers,
        )

    async def list_projects(
        self, *, include_archived: bool = False, source: str | None = None
    ) -> list[Project]:
        rows = await self._cache.list_project_rows(source=source)
        projects = [row_to_project(r) for r in rows]
        if not include_archived:
            projects = [p for p in projects if not p.archived]
        return projects

    async def projects_by_ids(self, ids: list[str]) -> list[Project]:
        """Projects for ``ids`` in that order, archived ones too; unknown ids are skipped."""
        rows = {str(r["id"]): r for r in await self._cache.get_project_rows_by_ids(ids)}
        return [row_to_project(rows[i]) for i in ids if i in rows]

    async def list_tags(self) -> list[Tag]:
        rows = await self._cache.list_tag_rows()
        return [row_to_tag(r) for r in rows]

    def _check_source(self, name: str) -> None:
        """``source:x`` must name an enabled source, so a typo is an error and not zero results."""
        known = frozenset(self._source_names())
        if name not in known:
            raise ValidationError(
                field="query",
                reason=unknown_filter_reason("source", name, "an enabled source", known),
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
        syntax = parsed.to_filters(self._day, stale_days=STALE_DAYS)
        if parsed.ref is not None and parsed.number is None:
            syntax = replace(syntax, ref_matches=_ref_matches(parsed.ref))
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
        sort: SearchSort = "best",
    ) -> list[SearchHit]:
        text, source, filters = self._resolve_search(text, source, filters)
        pairs = await self._cache.search_items_with_snippets(
            text, limit=limit, offset=offset, source=source, filters=filters, sort=sort
        )
        tagged = await self._items_with_tags([row for row, _ in pairs])
        return [
            SearchHit(item=item, snippet=snip)
            for item, (_, snip) in zip(tagged, pairs, strict=True)
        ]

    async def review(self, since: datetime) -> ReviewBuckets:
        # Each bucket is its own bounded SQL query instead of one 10k-row scan filtered in Python;
        # the totals are counted in SQL so they stay exact past the cap.
        filters = _review_filters(since)
        rows = {
            name: await self._cache.find_item_rows(
                **f, **_bucket_order(name), limit=REVIEW_BUCKET_LIMIT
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

    async def review_bucket(
        self, since: datetime, bucket: str, *, after: tuple[str, str] | None, limit: int
    ) -> tuple[list[Item], int]:
        """One review bucket after the ``(sort_value, item_id)`` keyset ``after`` (in the order
        ``review`` shows it), and its size."""
        found = _review_filters(since)[bucket]
        return await self._bucket(found, bucket, after=after, limit=limit)

    async def today_bucket(
        self, bucket: str, *, after: tuple[str, str] | None, limit: int
    ) -> tuple[list[Item], int]:
        """One of today's SQL-backed buckets (not planned_today) after the keyset ``after``, in
        the order ``BUCKET_ORDER`` gives it, and its size."""
        found = self._today_filters()[bucket]
        return await self._bucket(found, bucket, after=after, limit=limit)

    async def _bucket(
        self, found: dict[str, Any], bucket: str, *, after: tuple[str, str] | None, limit: int
    ) -> tuple[list[Item], int]:
        """A bucket's page and its size, read side by side."""
        rows, total = await asyncio.gather(
            self._cache.find_item_rows(**found, **_bucket_order(bucket), limit=limit, after=after),
            self._cache.count_item_rows(**found),
        )
        return [row_to_item(r) for r in rows], total

    async def planned_today(self) -> list[Item]:
        """Open, awake tasks planned for today or an earlier day, not due today or overdue."""
        today = self._day.today()
        tomorrow = self._day.start_of(today + timedelta(days=1))
        planned = await self._planned_today(today.isoformat(), skip=set(), source=None)
        return [i for i in planned if i.due_at is None or i.due_at >= tomorrow]

    def _today_filters(self) -> dict[str, dict[str, Any]]:
        """Row filters of today's buckets that live in SQL, without paging or order (the caller
        adds those); planned_today reads the plans."""
        today = self._day.today()
        start = self._day.start_of(today)
        tomorrow = self._day.start_of(today + timedelta(days=1))
        yesterday = self._day.start_of(today - timedelta(days=1))
        queries = {
            "overdue": self._overdue_query(),
            "due_today": self._due_today_query(),
            "snoozed_waking_today": ItemQuery(
                include_snoozed=True, snoozed_between=(start, tomorrow)
            ),
            "recently_done": ItemQuery(is_task=True, done=True, done_after=yesterday),
        }
        paging = {"after", "limit", "offset", "order_by", "order"}
        return {
            name: {k: v for k, v in query.row_filters().items() if k not in paging}
            for name, query in queries.items()
        }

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
        overdue, due_today, planned_today = await self.today_to_act_on(
            source=source, limit=limit, overdue_limit=overdue_limit
        )
        snoozed_waking_today = await self.find_items(
            ItemQuery(include_snoozed=True, snoozed_between=(start, tomorrow), limit=snoozed_limit),
            source=source,
        )
        recently_done = await self.find_items(
            ItemQuery(is_task=True, done=True, done_after=yesterday, limit=done_limit),
            source=source,
        )
        return TodayBuckets(
            overdue=tuple(overdue),
            due_today=tuple(due_today),
            snoozed_waking_today=tuple(snoozed_waking_today),
            recently_done=tuple(recently_done),
            planned_today=tuple(planned_today),
        )

    async def today_to_act_on(
        self, *, source: str | None = None, limit: int = NO_LIMIT, overdue_limit: int | None = None
    ) -> tuple[list[Item], list[Item], list[Item]]:
        """Today's overdue, due-today and planned tasks, as :meth:`today` lists them."""
        overdue = await self.find_items(
            self._overdue_query(limit=limit if overdue_limit is None else overdue_limit),
            source=source,
        )
        due_today = await self.find_items(self._due_today_query(limit=limit), source=source)
        planned_today = await self._planned_today(
            self._day.today().isoformat(),
            skip={str(i.id) for i in (*overdue, *due_today)},
            source=source,
        )
        return overdue, due_today, planned_today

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

    def inbox_query(self, *, limit: int = NO_LIMIT) -> ItemQuery:
        """The owner's Inbox: open tasks with no project and no date, newest capture first."""
        return ItemQuery(
            is_task=True,
            done=False,
            no_project=True,
            has_due=False,
            order_by="created",
            order="desc",
            limit=limit,
        )

    async def inbox(self, *, limit: int = 500, source: str | None = None) -> list[Item]:
        return await self.find_items(self.inbox_query(limit=limit), source=source)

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

    async def recent_activity(self, limit: int = 10) -> list[ActivityEvent]:
        """Each item's latest event, newest first (ties by id), for Today's Recent block.

        Read from the items, not the change log: the log is pruned, so a quiet workspace would
        show nothing. An event is never later than its item's ``updated_at``, so items are read
        newest-updated first until no unread item can beat the oldest event kept; the change
        log only adds who made each change.
        """
        batch, offset = max(limit * 3, 30), 0
        events: list[ActivityEvent] = []
        while True:
            rows = await self.find_items(
                ItemQuery(
                    order_by="updated",
                    order="desc",
                    limit=batch,
                    offset=offset,
                    include_archived=True,
                    include_snoozed=True,
                ),
            )
            for it in rows:
                kind, when = classify_activity(it)
                events.append(
                    ActivityEvent(kind=kind, item_id=it.id, title=it.title, occurred_at=when)
                )
            events.sort(key=lambda e: (e.occurred_at, str(e.item_id)), reverse=True)
            if len(rows) < batch:
                break
            if len(events) >= limit and rows[-1].updated_at < events[limit - 1].occurred_at:
                break
            offset += batch
        events = events[:limit]
        latest = await self._cache.get_latest_changes_by_ids([str(e.item_id) for e in events])
        return [
            replace(e, actor=str(latest[str(e.item_id)]["actor_label"]))
            if str(e.item_id) in latest
            else e
            for e in events
        ]

    async def briefing_totals(self) -> dict[str, int]:
        """Full size of each briefing bucket before de-duplication and caps."""
        cutoff = self._clock() - timedelta(days=STALE_DAYS)
        return {
            "overdue": await self._cache.count_item_rows(**self._overdue_query().row_filters()),
            "due_today": await self._cache.count_item_rows(**self._due_today_query().row_filters()),
            "inbox": await self._cache.count_item_rows(**self.inbox_query().row_filters()),
            "assigned_to_me": await self._cache.count_item_rows(assigned_to_me=True),
            "stale": await self._cache.count_item_rows(
                **ItemQuery(is_task=True, done=False, updated_before=cutoff).row_filters()
            ),
        }


def _ref_matches(ref: str) -> tuple[tuple[str, str], ...]:
    """The (source, external id pattern) pairs a source's own reference ("repo#42") names."""
    found = ((spec.name, spec.item_ref_pattern) for spec in lookup.specs())
    return tuple(
        (name, pattern)
        for name, to_pattern in found
        if to_pattern is not None and (pattern := to_pattern(ref))
    )


__all__ = [
    "STALE_DAYS",
    "ViewsCollaborator",
]
