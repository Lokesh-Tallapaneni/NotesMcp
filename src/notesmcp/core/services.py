"""ItemService — application use-cases for items."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import UTC, datetime

from notesmcp.core.errors import BlockedByDependenciesError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId, new_item_id, new_project_id
from notesmcp.core.models import Item, Project
from notesmcp.core.ports import StorageAdapter

MAX_TITLE_LEN = 200
Clock = Callable[[], datetime]


def _default_clock() -> datetime:
    return datetime.now(UTC)


def _normalize_tag_name(name: str) -> str:
    cleaned = name.strip().lower().replace(" ", "-")
    if not cleaned:
        raise ValidationError(field="tags", reason="tag name must not be empty")
    return cleaned


def _first_line(body: str) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:MAX_TITLE_LEN]
    return ""


class ItemService:
    """Application service for item capture and editing use-cases."""

    def __init__(self, *, adapter: StorageAdapter, clock: Clock = _default_clock) -> None:
        self._adapter = adapter
        self._clock = clock

    # capture & edit ------------------------------------------------------
    def add_item(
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
        body = body or ""
        title = title or _first_line(body)
        if not title:
            raise ValidationError(field="title", reason="must not be empty")
        if len(title) > MAX_TITLE_LEN:
            raise ValidationError(field="title", reason=f"must be <= {MAX_TITLE_LEN} chars")
        if project_id is not None:
            self._adapter.get_project(project_id)  # raises NotFoundError if missing
        if snoozed_until is not None and snoozed_until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")

        tag_ids = frozenset(
            self._adapter.get_or_create_tag(_normalize_tag_name(t)).id for t in tags
        )
        now = self._clock()
        item = Item(
            id=new_item_id(),
            title=title.strip(),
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
        self._adapter.create_item(item)
        return item

    def update_item(
        self,
        item_id: ItemId,
        *,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
    ) -> Item:
        current = self._adapter.get_item(item_id)
        new_title = current.title if title is None else title.strip()
        if not new_title:
            raise ValidationError(field="title", reason="must not be empty")
        if len(new_title) > MAX_TITLE_LEN:
            raise ValidationError(field="title", reason=f"must be <= {MAX_TITLE_LEN} chars")
        updated = replace(
            current,
            title=new_title,
            body=current.body if body is None else body,
            is_task=current.is_task if is_task is None else is_task,
            updated_at=self._clock(),
        )
        self._adapter.update_item(updated)
        return updated

    def set_body(self, item_id: ItemId, body: str) -> Item:
        current = self._adapter.get_item(item_id)
        updated = replace(current, body=body, updated_at=self._clock())
        self._adapter.update_item(updated)
        return updated

    def archive_item(self, item_id: ItemId) -> None:
        self._adapter.archive_item(item_id)

    # task state ---------------------------------------------------------
    def mark_done(self, item_id: ItemId, *, force: bool = False) -> Item:
        current = self._adapter.get_item(item_id)
        if not current.is_task:
            raise ValidationError(field="is_task", reason="item is a note, not a task")
        if not force:
            unresolved = tuple(
                bid
                for bid in self._adapter.list_blockers(item_id)
                if not self._adapter.get_item(bid).done
            )
            if unresolved:
                raise BlockedByDependenciesError(blocker_ids=unresolved)
        now = self._clock()
        updated = replace(current, done=True, done_at=now, updated_at=now)
        self._adapter.update_item(updated)
        return updated

    def mark_undone(self, item_id: ItemId) -> Item:
        current = self._adapter.get_item(item_id)
        updated = replace(current, done=False, done_at=None, updated_at=self._clock())
        self._adapter.update_item(updated)
        return updated

    def snooze(self, item_id: ItemId, until: datetime) -> Item:
        if until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")
        current = self._adapter.get_item(item_id)
        updated = replace(current, snoozed_until=until, updated_at=self._clock())
        self._adapter.update_item(updated)
        return updated

    def set_due(self, item_id: ItemId, due: datetime | None) -> Item:
        current = self._adapter.get_item(item_id)
        updated = replace(current, due_at=due, updated_at=self._clock())
        self._adapter.update_item(updated)
        return updated

    def add_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        # ensures both exist
        self._adapter.get_item(blocker_id)
        self._adapter.get_item(blocked_id)
        self._adapter.add_dependency(blocker=blocker_id, blocked=blocked_id)

    # organize -----------------------------------------------------------
    def set_project(self, item_id: ItemId, project_id: ProjectId | None) -> Item:
        current = self._adapter.get_item(item_id)
        if project_id is not None:
            self._adapter.get_project(project_id)
        updated = replace(current, project_id=project_id, updated_at=self._clock())
        self._adapter.update_item(updated)
        return updated

    def add_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        current = self._adapter.get_item(item_id)
        new_ids = frozenset(
            self._adapter.get_or_create_tag(_normalize_tag_name(n)).id for n in names
        )
        updated = replace(current, tag_ids=current.tag_ids | new_ids, updated_at=self._clock())
        self._adapter.update_item(updated)
        return updated

    def remove_tags(self, item_id: ItemId, names: Iterable[str]) -> Item:
        current = self._adapter.get_item(item_id)
        drop_ids = frozenset(
            self._adapter.get_or_create_tag(_normalize_tag_name(n)).id for n in names
        )
        updated = replace(current, tag_ids=current.tag_ids - drop_ids, updated_at=self._clock())
        self._adapter.update_item(updated)
        return updated

    def remove_dependency(self, blocker_id: ItemId, blocked_id: ItemId) -> None:
        self._adapter.remove_dependency(blocker=blocker_id, blocked=blocked_id)

    # projects -----------------------------------------------------------
    def create_project(self, name: str, parent_id: ProjectId | None = None) -> Project:
        if not name.strip():
            raise ValidationError(field="name", reason="must not be empty")
        if parent_id is not None:
            self._adapter.get_project(parent_id)
        now = self._clock()
        project = Project(
            id=new_project_id(),
            name=name.strip(),
            parent_id=parent_id,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        self._adapter.create_project(project)
        return project

    def rename_project(self, project_id: ProjectId, name: str) -> Project:
        if not name.strip():
            raise ValidationError(field="name", reason="must not be empty")
        current = self._adapter.get_project(project_id)
        updated = replace(current, name=name.strip(), updated_at=self._clock())
        self._adapter.update_project(updated)
        return updated

    def move_project(self, project_id: ProjectId, new_parent_id: ProjectId | None) -> Project:
        current = self._adapter.get_project(project_id)
        if new_parent_id is not None:
            self._adapter.get_project(new_parent_id)
        updated = replace(current, parent_id=new_parent_id, updated_at=self._clock())
        self._adapter.update_project(updated)  # adapter enforces cycle
        return updated

    def archive_project(self, project_id: ProjectId) -> None:
        self._adapter.archive_project(project_id)
