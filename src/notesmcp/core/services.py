"""ItemService — application use-cases for items."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from notesmcp.core.clock import UTC_ZONE, Clock, LocalDay, utc_now
from notesmcp.core.errors import (
    BlockedByDependenciesError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId, TagId, new_item_id, new_project_id
from notesmcp.core.models import (
    Item,
    ItemQuery,
    Project,
    Tag,
    first_line,
    is_local,
    normalize_tag_name,
    normalize_tag_names,
    require_unique_sibling_name,
    validate_body,
    validate_project_name,
    validate_title,
)
from notesmcp.core.ports import BackendInfo, RemoteAdapter, StorageAdapter
from notesmcp.core.views import (
    ActivityEvent,
    ItemView,
    ReviewBuckets,
    SearchHit,
    TodayBuckets,
    classify_activity,
)


def _reject_cross_source(source: str | None) -> None:
    """Single-backend ItemService only knows the local pseudo-source."""
    if source is not None and not is_local(source):
        raise ValidationError(
            field="source",
            reason=(
                "single-backend ItemService does not support cross-source filtering "
                f"(got {source!r})"
            ),
        )


class ItemService:
    """Application service for item capture and editing use-cases."""

    def __init__(
        self,
        *,
        adapter: StorageAdapter | RemoteAdapter,
        clock: Clock = utc_now,
        zone: ZoneInfo = UTC_ZONE,
    ) -> None:
        self._adapter: StorageAdapter | RemoteAdapter = adapter
        self._clock = clock
        self._local_day = LocalDay(zone=zone, clock=clock)

    @property
    def local_day(self) -> LocalDay:
        """Calendar days in this service's time zone, on its clock."""
        return self._local_day

    @property
    def adapter(self) -> StorageAdapter | RemoteAdapter:
        """The bound backend adapter.

        Public accessor so ``operations/`` can identify what kind of adapter
        is behind an ItemService without reaching into the private
        ``_adapter`` attribute (F15).
        """
        return self._adapter

    async def close(self) -> None:
        """Release the underlying adapter's resources.

        Public counterpart to ``AggregatorService.close_adapter`` so the web
        lifespan can shut either service down without reaching into private
        attributes.
        """
        await self._adapter.close()

    # capture & edit ------------------------------------------------------
    async def add_item(
        self,
        *,
        title: str | None = None,
        body: str | None = None,
        project_id: ProjectId | None = None,
        tags: Iterable[str] = (),
        is_task: bool = False,
        due_at: datetime | None = None,
        snoozed_until: datetime | None = None,
    ) -> Item:
        body = validate_body(body)
        title = validate_title(title or first_line(body))
        if project_id is not None:
            await self._adapter.get_project(project_id)
        if snoozed_until is not None and snoozed_until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")

        tag_ids_list: list[TagId] = []
        for t in normalize_tag_names(tags):
            tag = await self._adapter.get_or_create_tag(t)
            tag_ids_list.append(tag.id)
        tag_ids = frozenset(tag_ids_list)

        now = self._clock()
        item = Item(
            id=new_item_id(),
            title=title,
            body=body,
            is_task=is_task,
            done=False,
            done_at=None,
            due_at=due_at,
            snoozed_until=snoozed_until,
            project_id=project_id,
            tag_ids=tag_ids,
            created_at=now,
            updated_at=now,
            archived=False,
        )
        await self._adapter.create_item(item)
        return item

    async def duplicate_item(self, item_id: ItemId, *, title_suffix: str = " (copy)") -> Item:
        """Create a fresh item that mirrors ``item_id``'s title/body/tags/project.

        Not copied: done state, done_at, due_at, snoozed_until, dependencies,
        incoming/outgoing links. The new item always starts fresh — the user
        gets a clean workspace they can edit without disturbing the original.
        """
        source_item = await self._adapter.get_item(item_id)
        tag_names = [t.name for t in await self._adapter.list_tags() if t.id in source_item.tag_ids]
        return await self.add_item(
            title=(source_item.title or "") + title_suffix,
            body=source_item.body,
            project_id=source_item.project_id,
            tags=tag_names,
            is_task=source_item.is_task,
        )

    async def update_item(
        self,
        item_id: ItemId,
        *,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
    ) -> Item:
        current = await self._adapter.get_item(item_id)
        new_title = current.title if title is None else validate_title(title)
        updated = replace(
            current,
            title=new_title,
            body=current.body if body is None else validate_body(body),
            is_task=current.is_task if is_task is None else is_task,
            updated_at=self._clock(),
        )
        await self._adapter.update_item(updated)
        return updated

    async def set_body(self, item_id: ItemId, body: str) -> Item:
        body = validate_body(body)
        current = await self._adapter.get_item(item_id)
        updated = replace(current, body=body, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def archive_item(self, item_id: ItemId) -> None:
        await self._adapter.archive_item(item_id)

    # task state ---------------------------------------------------------
    async def mark_done(self, item_id: ItemId, *, force: bool = False) -> Item:
        current = await self._adapter.get_item(item_id)
        if not current.is_task:
            raise ValidationError(
                field="is_task",
                reason=(
                    "Only tasks can be marked done. This item is a note; turn it into a task first."
                ),
            )
        if not force:
            unresolved_list: list[ItemId] = []
            for bid in await self._adapter.list_blockers(item_id):
                blocker = await self._adapter.get_item(bid)
                if not blocker.done:
                    unresolved_list.append(bid)
            if unresolved_list:
                raise BlockedByDependenciesError(blocker_ids=tuple(unresolved_list))
        now = self._clock()
        updated = replace(current, done=True, done_at=now, updated_at=now)
        await self._adapter.update_item(updated)
        return updated

    async def mark_undone(self, item_id: ItemId) -> Item:
        current = await self._adapter.get_item(item_id)
        updated = replace(current, done=False, done_at=None, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def snooze(self, item_id: ItemId, until: datetime) -> Item:
        if until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")
        current = await self._adapter.get_item(item_id)
        updated = replace(current, snoozed_until=until, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def unsnooze(self, item_id: ItemId) -> Item:
        """Clear an item's snooze — item becomes visible in default reads again."""
        current = await self._adapter.get_item(item_id)
        if current.snoozed_until is None:
            return current
        updated = replace(current, snoozed_until=None, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def set_due(self, item_id: ItemId, due: datetime | None) -> Item:
        current = await self._adapter.get_item(item_id)
        updated = replace(current, due_at=due, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def add_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        await self._adapter.get_item(blocker_id)
        await self._adapter.get_item(blocked_id)
        await self._adapter.add_dependency(blocker=blocker_id, blocked=blocked_id)

    # organize -----------------------------------------------------------
    async def set_project(self, item_id: ItemId, project_id: ProjectId | None) -> Item:
        current = await self._adapter.get_item(item_id)
        if project_id is not None:
            await self._adapter.get_project(project_id)
        updated = replace(current, project_id=project_id, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def add_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        current = await self._adapter.get_item(item_id)
        new_ids_list: list[TagId] = []
        for n in normalize_tag_names(names):
            tag = await self._adapter.get_or_create_tag(n)
            new_ids_list.append(tag.id)
        new_ids = frozenset(new_ids_list)
        updated = replace(current, tag_ids=current.tag_ids | new_ids, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def remove_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        current = await self._adapter.get_item(item_id)
        drop_ids_list: list[TagId] = []
        for n in names:
            tag = await self._adapter.get_or_create_tag(normalize_tag_name(n))
            drop_ids_list.append(tag.id)
        drop_ids = frozenset(drop_ids_list)
        updated = replace(current, tag_ids=current.tag_ids - drop_ids, updated_at=self._clock())
        await self._adapter.update_item(updated)
        return updated

    async def remove_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        await self._adapter.remove_dependency(blocker=blocker_id, blocked=blocked_id)

    # projects -----------------------------------------------------------
    async def _require_free_name(
        self, name: str, parent_id: ProjectId | None, *, exclude_id: ProjectId | None = None
    ) -> None:
        """Two active projects under one parent never share a name (ConflictError, 409)."""
        siblings = [
            {"id": p.id, "name": p.name, "parent_id": p.parent_id, "archived": p.archived}
            for p in await self._adapter.list_projects(include_archived=False)
        ]
        require_unique_sibling_name(
            name,
            str(parent_id) if parent_id is not None else None,
            siblings,
            exclude_id=str(exclude_id) if exclude_id is not None else None,
        )

    async def create_project(self, name: str, parent_id: ProjectId | None = None) -> Project:
        name = validate_project_name(name)
        if parent_id is not None:
            await self._adapter.get_project(parent_id)
        await self._require_free_name(name, parent_id)
        now = self._clock()
        project = Project(
            id=new_project_id(),
            name=name.strip(),
            parent_id=parent_id,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        await self._adapter.create_project(project)
        return project

    async def rename_project(self, project_id: ProjectId, name: str) -> Project:
        name = validate_project_name(name)
        current = await self._adapter.get_project(project_id)
        await self._require_free_name(name, current.parent_id, exclude_id=project_id)
        updated = replace(current, name=name.strip(), updated_at=self._clock())
        await self._adapter.update_project(updated)
        return updated

    async def move_project(self, project_id: ProjectId, new_parent_id: ProjectId | None) -> Project:
        current = await self._adapter.get_project(project_id)
        if new_parent_id is not None:
            await self._adapter.get_project(new_parent_id)
        if not current.archived:
            await self._require_free_name(current.name, new_parent_id, exclude_id=project_id)
        updated = replace(current, parent_id=new_parent_id, updated_at=self._clock())
        await self._adapter.update_project(updated)
        return updated

    async def archive_project(self, project_id: ProjectId) -> None:
        await self._adapter.archive_project(project_id)

    async def get_project(self, project_id: ProjectId) -> Project:
        return await self._adapter.get_project(project_id)

    async def list_projects(
        self, *, include_archived: bool = False, source: str | None = None
    ) -> list[Project]:
        _reject_cross_source(source)
        return await self._adapter.list_projects(include_archived=include_archived)

    async def list_tags(self) -> list[Tag]:
        return await self._adapter.list_tags()

    async def backend_info(self) -> BackendInfo:
        return await self._adapter.backend_info()

    async def sync_status(self) -> dict[str, Any]:
        """Diagnostic snapshot of cache/rate-limit state. Raises if backend has no remote."""
        if not isinstance(self._adapter, RemoteAdapter):
            raise ValidationError(field="backend", reason="backend has no sync_status")
        return await self._adapter.sync_status()

    async def sync(self) -> None:
        """Pull from the remote backend into the local cache."""
        await self._adapter.sync()

    # read & review ------------------------------------------------------
    async def find_items(self, query: ItemQuery, *, source: str | None = None) -> list[Item]:
        _reject_cross_source(source)
        return await self._adapter.find_items(query)

    async def get_item(self, item_id: ItemId) -> ItemView:
        item = await self._adapter.get_item(item_id)
        project_name = (
            (await self._adapter.get_project(item.project_id)).name
            if item.project_id is not None
            else None
        )
        all_tags = await self._adapter.list_tags()
        tags_by_id = {t.id: t.name for t in all_tags}
        tag_names = tuple(sorted(tags_by_id[tid] for tid in item.tag_ids if tid in tags_by_id))
        blockers = tuple(await self._adapter.list_blockers(item_id))
        blocked_by = tuple(await self._adapter.list_blocked_by_item(item_id))
        return ItemView(
            item=item,
            project_name=project_name,
            tag_names=tag_names,
            blockers=blockers,
            blocked_by=blocked_by,
        )

    async def search(self, text: str, limit: int = 50, *, source: str | None = None) -> list[Item]:
        _reject_cross_source(source)
        return await self._adapter.search(text, limit=limit)

    async def search_with_snippets(
        self, text: str, limit: int = 50, *, offset: int = 0, source: str | None = None
    ) -> list[SearchHit]:
        _reject_cross_source(source)
        items = (await self._adapter.search(text, limit=offset + limit))[offset:]
        # Single-backend adapters don't expose FTS snippets; return items with
        # empty excerpts so callers get a uniform shape across service types.
        return [SearchHit(item=i, snippet="") for i in items]

    async def today(self, *, source: str | None = None) -> TodayBuckets:
        _reject_cross_source(source)
        day = self._local_day
        today = day.today()
        start = day.start_of(today)
        tomorrow = day.start_of(today + timedelta(days=1))
        yesterday = day.start_of(today - timedelta(days=1))
        overdue = await self._adapter.find_items(
            ItemQuery(is_task=True, done=False, due_before=start, order_by="due", order="asc")
        )
        due_today = await self._adapter.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                due_after=start,
                due_before=tomorrow,
                order_by="due",
                order="asc",
            )
        )
        snoozed_all = await self._adapter.find_items(ItemQuery(include_snoozed=True))
        snoozed_waking_today = [
            i
            for i in snoozed_all
            if i.snoozed_until is not None and start <= i.snoozed_until < tomorrow
        ]
        recent_done = await self._adapter.find_items(ItemQuery(is_task=True, done=True))
        recently_done = [i for i in recent_done if i.done_at is not None and i.done_at >= yesterday]
        return TodayBuckets(
            overdue=tuple(overdue),
            due_today=tuple(due_today),
            snoozed_waking_today=tuple(snoozed_waking_today),
            recently_done=tuple(recently_done),
        )

    async def inbox(self, *, source: str | None = None) -> list[Item]:
        _reject_cross_source(source)
        items = await self._adapter.find_items(ItemQuery(limit=10_000))
        return [i for i in items if i.project_id is None]

    async def review(self, since: datetime) -> ReviewBuckets:
        all_items = await self._adapter.find_items(ItemQuery(limit=10_000))
        created = [i for i in all_items if i.created_at >= since]
        completed = [
            i for i in all_items if i.done and i.done_at is not None and i.done_at >= since
        ]
        still_open = [i for i in all_items if i.is_task and not i.done]
        stale = [i for i in still_open if i.updated_at < since]
        return ReviewBuckets(
            created=tuple(created),
            completed=tuple(completed),
            still_open=tuple(still_open),
            stale=tuple(stale),
        )

    async def ready_to_work(self, limit: int = 50, *, source: str | None = None) -> list[Item]:
        _reject_cross_source(source)
        return await self._adapter.find_items(
            ItemQuery(is_task=True, done=False, ready_only=True, limit=limit)
        )

    async def stale_open_tasks(
        self, min_age_days: int, limit: int = 50, *, source: str | None = None
    ) -> list[Item]:
        """Open tasks whose updated_at is older than `min_age_days`.

        Accuracy depends on the over-fetch multiplier: use a generous `limit`
        when surveying a busy workspace. For exact filtering add updated_before
        to ItemQuery (v2 work).
        """
        _reject_cross_source(source)
        if min_age_days < 1:
            raise ValidationError(field="min_age_days", reason="must be >= 1")
        if limit < 1:
            raise ValidationError(field="limit", reason="must be >= 1")
        cutoff = self._clock() - timedelta(days=min_age_days)
        # Over-fetch and filter in Python — see ItemQuery for the absence of
        # updated_before. Multiplier is per-call so callers control accuracy.
        rows = await self._adapter.find_items(
            ItemQuery(
                is_task=True,
                done=False,
                order_by="updated",
                order="asc",
                limit=limit * 5,
            )
        )
        return [it for it in rows if it.updated_at < cutoff][:limit]

    async def recent_activity(
        self, limit: int = 10, *, source: str | None = None
    ) -> list[ActivityEvent]:
        _reject_cross_source(source)
        # Over-fetch so archived items surface even when sorted below recent edits
        rows = await self._adapter.find_items(
            ItemQuery(
                order_by="updated",
                order="desc",
                limit=max(limit * 3, 30),
                include_archived=True,
                include_snoozed=True,
            )
        )
        events: list[ActivityEvent] = []
        for it in rows:
            kind, when = classify_activity(it)
            events.append(ActivityEvent(kind=kind, item_id=it.id, title=it.title, occurred_at=when))
        events.sort(key=lambda e: e.occurred_at, reverse=True)
        return events[:limit]
