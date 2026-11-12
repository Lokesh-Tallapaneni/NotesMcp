"""The cache-side reads every cached remote adapter shares; remote verbs stay per backend."""

from __future__ import annotations

from typing import Any, ClassVar

from notesmcp.adapters.row_utils import parse_tag_csv
from notesmcp.core.errors import CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag


class CachedRemoteAdapterBase:
    """Reads, search and the local dependency graph, all served from the adapter's SQLite cache.

    A backend supplies ``_cache`` and the three row mappers. It keeps its own writes, sync loop
    and ``sync_status`` (their shape differs per backend).
    """

    _cache: Any
    # Remote backends whose items are always tasks answer note-only queries with nothing.
    _tasks_only: ClassVar[bool] = True

    def _row_to_item(self, row: dict[str, Any], tag_ids: frozenset[TagId]) -> Item:
        raise NotImplementedError

    def _row_to_project(self, row: dict[str, Any]) -> Project:
        raise NotImplementedError

    def _row_to_tag(self, row: dict[str, Any]) -> Tag:
        raise NotImplementedError

    async def get_item(self, item_id: ItemId) -> Item:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = await self._cache.get_item_tag_ids(item_id)
        return self._row_to_item(row, frozenset(TagId(t) for t in tag_ids))

    async def find_items(self, query: ItemQuery) -> list[Item]:
        if self._tasks_only and query.is_task is False:
            return []
        rows = await self._cache.find_item_rows(
            project_id=str(query.project_id) if query.project_id else None,
            tag_ids=frozenset(str(t) for t in query.tag_ids),
            is_task=query.is_task,
            done=query.done,
            due_before=query.due_before.isoformat() if query.due_before else None,
            due_after=query.due_after.isoformat() if query.due_after else None,
            include_snoozed=query.include_snoozed,
            include_archived=query.include_archived,
            ready_only=query.ready_only,
            limit=query.limit,
            offset=query.offset,
            order_by=query.order_by,
            order=query.order,
        )
        return [self._row_to_item(r, parse_tag_csv(r["tag_ids_csv"])) for r in rows]

    async def get_project(self, project_id: ProjectId) -> Project:
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return self._row_to_project(row)

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        rows = await self._cache.list_project_rows(include_archived=include_archived)
        return [self._row_to_project(r) for r in rows]

    async def list_tags(self) -> list[Tag]:
        rows = await self._cache.list_tag_rows()
        return [self._row_to_tag(r) for r in rows]

    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        if blocker == blocked:
            raise CycleError("item cannot block itself")
        if await self._cache.get_item_row(blocker) is None:
            raise NotFoundError(f"item {blocker} not found")
        if await self._cache.get_item_row(blocked) is None:
            raise NotFoundError(f"item {blocked} not found")
        if await self._cache.has_dep_cycle(str(blocker), str(blocked)):
            raise CycleError(f"dependency {blocker} -> {blocked} would create a cycle")
        await self._cache.add_dependency(str(blocker), str(blocked))

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        await self._cache.remove_dependency(str(blocker), str(blocked))

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blockers(str(item_id))
        return [ItemId(i) for i in ids]

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blocked_by(str(item_id))
        return [ItemId(i) for i in ids]

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        rows = await self._cache.search_item_rows(text, limit)
        return [self._row_to_item(r, parse_tag_csv(r["tag_ids_csv"])) for r in rows]


__all__ = ["CachedRemoteAdapterBase"]
