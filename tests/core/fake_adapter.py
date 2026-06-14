from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from notesmcp.core.errors import ConflictError, CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, new_tag_id
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo


class FakeAdapter:
    """In-memory async StorageAdapter. Reference behavior for the conformance suite."""

    def __init__(self) -> None:
        self._items: dict[ItemId, Item] = {}
        self._projects: dict[ProjectId, Project] = {}
        self._tags_by_name: dict[str, Tag] = {}
        # blocked_id -> set of blocker_ids that gate it
        self._blockers: dict[ItemId, set[ItemId]] = defaultdict(set)
        # blocker_id -> set of blocked_ids it gates
        self._blocked: dict[ItemId, set[ItemId]] = defaultdict(set)

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def migrate(self) -> None:
        return None

    async def sync(self) -> None:
        return None

    async def backend_info(self) -> BackendInfo:
        return {"backend": "fake", "identity": {}, "is_remote": False}

    async def schema_versions(self) -> list[int]:
        return [1]

    # items --------------------------------------------------------------
    async def get_item(self, item_id: ItemId) -> Item:
        if item_id not in self._items:
            raise NotFoundError(f"item {item_id} not found")
        return self._items[item_id]

    async def create_item(self, item: Item) -> None:
        if item.id in self._items:
            raise ConflictError(f"item {item.id} already exists")
        self._items[item.id] = item

    async def update_item(self, item: Item) -> None:
        if item.id not in self._items:
            raise NotFoundError(f"item {item.id} not found")
        self._items[item.id] = item

    async def archive_item(self, item_id: ItemId) -> None:
        current = await self.get_item(item_id)
        self._items[item_id] = replace(current, archived=True, updated_at=datetime.now(UTC))

    async def find_items(self, query: ItemQuery) -> list[Item]:
        items = list(self._items.values())
        if not query.include_archived:
            archived_projects = {p.id for p in self._projects.values() if p.archived}
            items = [
                i
                for i in items
                if not i.archived
                and (i.project_id is None or i.project_id not in archived_projects)
            ]
        if not query.include_snoozed:
            now = datetime.now(UTC)
            items = [i for i in items if i.snoozed_until is None or i.snoozed_until <= now]
        if query.project_id is not None:
            items = [i for i in items if i.project_id == query.project_id]
        if query.tag_ids:
            items = [i for i in items if query.tag_ids.issubset(i.tag_ids)]
        if query.is_task is not None:
            items = [i for i in items if i.is_task == query.is_task]
        if query.done is not None:
            items = [i for i in items if i.done == query.done]
        if query.due_before is not None:
            items = [i for i in items if i.due_at is not None and i.due_at < query.due_before]
        if query.due_after is not None:
            items = [i for i in items if i.due_at is not None and i.due_at >= query.due_after]
        if query.ready_only:
            items = [i for i in items if self._is_ready(i.id)]

        items.sort(key=_sort_key(query.order_by), reverse=(query.order == "desc"))
        return items[query.offset : query.offset + query.limit]

    def _is_ready(self, item_id: ItemId) -> bool:
        for blocker_id in self._blockers.get(item_id, set()):
            blocker = self._items.get(blocker_id)
            if blocker is None or blocker.archived or not blocker.done:
                return False
        return True

    # projects -----------------------------------------------------------
    async def get_project(self, project_id: ProjectId) -> Project:
        if project_id not in self._projects:
            raise NotFoundError(f"project {project_id} not found")
        return self._projects[project_id]

    async def create_project(self, project: Project) -> None:
        if project.id in self._projects:
            raise ConflictError(f"project {project.id} already exists")
        if project.parent_id is not None and project.parent_id not in self._projects:
            raise NotFoundError(f"parent project {project.parent_id} not found")
        self._projects[project.id] = project

    async def update_project(self, project: Project) -> None:
        if project.id not in self._projects:
            raise NotFoundError(f"project {project.id} not found")
        if project.parent_id is not None and self._would_create_cycle(
            project.id, project.parent_id
        ):
            raise CycleError(f"project {project.id} parent would create cycle")
        self._projects[project.id] = project

    def _would_create_cycle(self, project_id: ProjectId, new_parent_id: ProjectId) -> bool:
        cursor: ProjectId | None = new_parent_id
        seen: set[ProjectId] = set()
        while cursor is not None:
            if cursor == project_id:
                return True
            if cursor in seen:
                return False
            seen.add(cursor)
            parent = self._projects.get(cursor)
            cursor = parent.parent_id if parent else None
        return False

    async def archive_project(self, project_id: ProjectId) -> None:
        current = await self.get_project(project_id)
        self._projects[project_id] = replace(current, archived=True, updated_at=datetime.now(UTC))

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        projects = list(self._projects.values())
        if not include_archived:
            projects = [p for p in projects if not p.archived]
        return sorted(projects, key=lambda p: p.name.lower())

    # tags ---------------------------------------------------------------
    async def get_or_create_tag(self, name: str) -> Tag:
        if name in self._tags_by_name:
            return self._tags_by_name[name]
        tag = Tag(id=new_tag_id(), name=name)
        self._tags_by_name[name] = tag
        return tag

    async def list_tags(self) -> list[Tag]:
        return sorted(self._tags_by_name.values(), key=lambda t: t.name)

    # dependencies -------------------------------------------------------
    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        if blocker == blocked:
            raise CycleError("item cannot block itself")
        if self._would_create_dep_cycle(blocker, blocked):
            raise CycleError(f"dependency {blocker}->{blocked} would create cycle")
        self._blockers[blocked].add(blocker)
        self._blocked[blocker].add(blocked)

    def _would_create_dep_cycle(self, blocker: ItemId, blocked: ItemId) -> bool:
        seen: set[ItemId] = set()
        stack: list[ItemId] = [blocked]
        while stack:
            current = stack.pop()
            if current == blocker:
                return True
            if current in seen:
                continue
            seen.add(current)
            stack.extend(self._blocked.get(current, set()))
        return False

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        self._blockers.get(blocked, set()).discard(blocker)
        self._blocked.get(blocker, set()).discard(blocked)

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        return sorted(self._blockers.get(item_id, set()))

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        return sorted(self._blocked.get(item_id, set()))

    # search -------------------------------------------------------------
    async def search(self, text: str, limit: int = 50) -> list[Item]:
        needle = text.lower()
        matches = [
            i
            for i in self._items.values()
            if not i.archived and (needle in i.title.lower() or needle in i.body.lower())
        ]
        return matches[:limit]


def _sort_key(order_by: str) -> Callable[[Item], Any]:
    def key(item: Item) -> Any:
        if order_by == "created":
            return item.created_at
        if order_by == "due":
            return item.due_at or datetime.max.replace(tzinfo=UTC)
        if order_by == "title":
            return item.title.lower()
        return item.updated_at

    return key
