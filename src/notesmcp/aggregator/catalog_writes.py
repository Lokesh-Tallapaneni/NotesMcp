"""Local project and tag writes: create, rename, move, archive, restore, manage.

A base class of ``WritesCollaborator``; ``guard_methods`` guards these methods there.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._idempotency import _project_request_hash, validate_idempotency_key
from notesmcp.aggregator._row import iso_to_dt, row_to_project, row_to_tag
from notesmcp.aggregator.agent_rules import guard
from notesmcp.aggregator.caller_cache import CallerCache
from notesmcp.aggregator.write_gate import check_expected, parent_for_write, project_for_write
from notesmcp.core.errors import AdapterError, ConflictError, NotFoundError, ValidationError
from notesmcp.core.ids import ProjectId, new_project_id
from notesmcp.core.models import (
    LOCAL_SOURCE,
    Project,
    Tag,
    normalize_tag_name,
    require_unique_sibling_name,
    validate_project_name,
)
from notesmcp.security.scope import current_actor, current_request_id, is_agent

if TYPE_CHECKING:
    from collections.abc import Callable


class _Keep:
    """Marks "leave this field as it is" where ``None`` is a real value (a root project)."""


_KEEP = _Keep()


class CatalogWrites(CallerCache):
    """Project and tag mutations, mixed into ``WritesCollaborator`` (its cache and locks)."""

    _clock: Callable[[], datetime]
    _project_names: asyncio.Lock

    if TYPE_CHECKING:  # what the collaborator this is mixed into provides

        def _lock(self, source: str) -> asyncio.Lock: ...

        async def _replayed_target(self, kind: str, key: str, request_hash: str) -> str | None: ...

        async def _remember_key(
            self, kind: str, key: str, target_id: str, request_hash: str
        ) -> None: ...

        async def _require_local_project(self, project_id: str) -> dict[str, Any]: ...

        async def _get_or_create_tag(self, name: str) -> Tag: ...

    async def _read_back_project(self, project_id: str, when: str) -> dict[str, Any]:
        """The project row just written, or an ``AdapterError`` naming ``when`` if it is gone."""
        # Unfenced: a fence is worked out once per call, before a new sub-project existed.
        row = await self._base_cache.get_project_row(project_id)
        if row is None:
            raise AdapterError(
                backend=LOCAL_SOURCE, message=f"project {project_id} vanished {when}"
            )
        return row

    async def _save_project(
        self,
        row: dict[str, Any],
        *,
        now: datetime,
        name: str | None = None,
        parent_id: str | None | _Keep = _KEEP,
        archived: bool | None = None,
    ) -> None:
        """Write an existing local project row back, changing only what is given."""
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=str(row["name"]) if name is None else name,
            parent_id=(str(row["parent_id"]) if row["parent_id"] else None)
            if isinstance(parent_id, _Keep)
            else parent_id,
            archived=bool(row["archived"]) if archived is None else archived,
            created_at=iso_to_dt(row["created_at"]),
            updated_at=now,
        )

    # --- projects -------------------------------------------------------

    async def create_project(
        self,
        name: str,
        parent_id: ProjectId | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> Project:
        if idempotency_key is None:
            return await self._create_project(name, parent_id)
        name = validate_project_name(name)  # before the fingerprint reads it
        key = validate_idempotency_key(idempotency_key)
        request_hash = _project_request_hash(name=name, parent_id=parent_id)
        async with self._lock(LOCAL_SOURCE):
            seen = await self._replayed_target("project", key, request_hash)
            if seen is not None:
                row = await self._cache.get_project_row(seen)
                if row is not None:
                    return row_to_project(row)
            # The name lock before the transaction, the order every project write takes them.
            async with self._project_names, self._cache.transaction():
                project = await self._create_project_locked(name, parent_id)
                await self._remember_key("project", key, str(project.id), request_hash)
            return project

    async def _require_free_name(
        self, name: str, parent_id: str | None, *, exclude_id: str | None = None
    ) -> None:
        """Two active projects under one parent never share a name (ConflictError, 409)."""
        require_unique_sibling_name(
            name, parent_id, await self._cache.list_project_rows(), exclude_id=exclude_id
        )

    async def _create_project(self, name: str, parent_id: ProjectId | None) -> Project:
        async with self._project_names:
            return await self._create_project_locked(name, parent_id)

    async def _create_project_locked(self, name: str, parent_id: ProjectId | None) -> Project:
        name = validate_project_name(name)
        target = project_for_write(parent_id, field="parent_id")
        parent_id = ProjectId(target) if target is not None else None
        if parent_id is not None:
            parent = await self._cache.get_project_row(str(parent_id))
            if parent is None:
                raise NotFoundError(f"project not found: {parent_id}")
        await self._require_free_name(name, str(parent_id) if parent_id is not None else None)
        now = self._clock()
        pid = new_project_id()
        await self._cache.upsert_project(
            id=str(pid),
            source=LOCAL_SOURCE,
            external_id=None,
            name=name.strip(),
            parent_id=str(parent_id) if parent_id is not None else None,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        row = await self._read_back_project(str(pid), "immediately after create")
        return row_to_project(row)

    async def update_project(
        self,
        project_id: ProjectId,
        *,
        name: str | None = None,
        parent_id: ProjectId | None | _Keep = _KEEP,
        expected_updated_at: datetime | None = None,
    ) -> Project:
        """Rename or move a local project; ``parent_id=None`` moves it to the top."""
        async with self._project_names:
            return await self._update_project_locked(
                project_id, name, parent_id, expected_updated_at
            )

    async def _update_project_locked(
        self,
        project_id: ProjectId,
        name: str | None,
        parent_id: ProjectId | None | _Keep,
        expected_updated_at: datetime | None,
    ) -> Project:
        if name is not None:
            name = validate_project_name(name).strip()
        row = await self._require_local_project(str(project_id))
        check_expected(row, expected_updated_at, "project")
        old_parent = str(row["parent_id"]) if row["parent_id"] else None
        new_parent = old_parent if isinstance(parent_id, _Keep) else parent_id
        if new_parent != old_parent:
            new_parent = parent_for_write(new_parent, str(project_id))
        if new_parent is not None and new_parent != old_parent:
            await self._require_acyclic_parent(str(project_id), str(new_parent))
        if name is not None or (new_parent != old_parent and not row["archived"]):
            await self._require_free_name(
                name if name is not None else str(row["name"]),
                str(new_parent) if new_parent is not None else None,
                exclude_id=str(row["id"]),
            )
        await self._save_project(
            row,
            now=self._clock(),
            name=name,
            parent_id=_KEEP if isinstance(parent_id, _Keep) else new_parent,
        )
        updated = await self._read_back_project(str(project_id), "between write and read-back")
        return row_to_project(updated)

    async def _require_acyclic_parent(self, project_id: str, parent_id: str) -> None:
        """The new parent must exist and not be the project itself or one of its descendants."""
        seen: set[str] = set()
        cursor: str | None = parent_id
        while cursor is not None and cursor not in seen:
            if cursor == project_id:
                raise ValidationError(
                    field="parent_id",
                    reason="a project cannot sit inside itself or its own sub-projects",
                )
            seen.add(cursor)
            row = await self._cache.get_project_row(cursor)
            if row is None:
                raise NotFoundError(f"project not found: {cursor}")
            cursor = str(row["parent_id"]) if row["parent_id"] else None

    async def archive_project(
        self, project_id: ProjectId, *, expected_updated_at: datetime | None = None
    ) -> Project:
        row = await self._require_local_project(str(project_id))
        check_expected(row, expected_updated_at, "project")
        await guard(
            self._cache,
            "archive_project",
            item_id=f"project:{project_id}",
            synced=False,
            is_note=False,
        )
        await self._save_project(row, now=self._clock(), archived=True)
        archived = await self._read_back_project(str(project_id), "between write and read-back")
        return row_to_project(archived)

    async def unarchive_project(
        self, project_id: ProjectId, *, expected_updated_at: datetime | None = None
    ) -> tuple[Project, bool]:
        """Restore one archived project (not its archived sub-projects).

        Under an archived or missing parent it comes back at the top level; the flag says so.
        """
        async with self._project_names:
            return await self._unarchive_project_locked(project_id, expected_updated_at)

    async def _unarchive_project_locked(
        self, project_id: ProjectId, expected_updated_at: datetime | None
    ) -> tuple[Project, bool]:
        row = await self._require_local_project(str(project_id))
        check_expected(row, expected_updated_at, "project")
        if not row["archived"]:
            return row_to_project(row), False
        parent_id = str(row["parent_id"]) if row["parent_id"] else None
        moved_to_root = False
        if parent_id is not None:
            parent = await self._cache.get_project_row(parent_id)
            if parent is None or parent["archived"]:
                parent_id, moved_to_root = None, True
        await self._require_free_name(str(row["name"]), parent_id, exclude_id=str(row["id"]))
        await self._save_project(row, now=self._clock(), parent_id=parent_id, archived=False)
        restored = await self._read_back_project(str(project_id), "between write and read-back")
        return row_to_project(restored), moved_to_root

    async def get_project(self, project_id: ProjectId) -> Project:
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project not found: {project_id}")
        return row_to_project(row)

    async def _require_local_tag(self, tag_id: str) -> dict[str, Any]:
        """The tag row; a tag used by synced items belongs to the provider and is refused."""
        row = await self._cache.get_tag_row(tag_id)
        if row is None:
            raise NotFoundError(f"tag not found: {tag_id}")
        if await self._cache.count_synced_items_with_tag(tag_id):
            raise ValidationError(
                field="tag_id",
                reason=f"tag {row['name']!r} is used by synced items; change it at the source",
            )
        return row

    async def rename_tag(self, tag_id: str, name: str) -> tuple[Tag, int | None]:
        """Rename a local tag to a name no other tag has (a case-only rename changes nothing).

        Answers the tag and the logged change (None when nothing changed).
        """
        row = await self._require_local_tag(tag_id)
        new_name, old_name = normalize_tag_name(name), str(row["name"])
        if new_name == old_name:
            return row_to_tag(row), None
        existing = await self._cache.get_tag_by_name(new_name)
        if existing is not None:
            raise ConflictError(f"tag {new_name!r} already exists; merge into it instead")
        # The change and its log entry (its undo) land together or not at all.
        async with self._cache.transaction():
            await self._cache.rename_tag(tag_id, new_name)
            change = await self._log_tag_change("rename", tag_id, {"name": [old_name, new_name]})
        return row_to_tag({**row, "name": new_name}), change

    async def update_tag(self, tag_id: str, name: str) -> tuple[Tag, int | None]:
        """Give a local tag ``name``: a name no other tag has renames it, another tag's name
        merges it into that tag. Answers the tag that remains and the logged change."""
        existing = await self._cache.get_tag_by_name(normalize_tag_name(name))
        if existing is not None and str(existing["id"]) != tag_id:
            return await self.merge_tags(tag_id, str(existing["id"]))
        return await self.rename_tag(tag_id, name)

    async def merge_tags(self, tag_id: str, into_id: str) -> tuple[Tag, int]:
        """Fold a local tag into another existing tag; answers the tag that remains and the
        logged change."""
        row = await self._require_local_tag(tag_id)
        if into_id == tag_id:
            raise ValidationError(field="into_id", reason="cannot merge a tag into itself")
        into = await self._cache.get_tag_row(into_id)
        if into is None:
            raise NotFoundError(f"tag not found: {into_id}")
        async with self._cache.transaction():
            carried, gained = await self._cache.merge_tag(tag_id, into_id)
            change = await self._log_tag_change(
                "merge",
                tag_id,
                {
                    "name": [str(row["name"]), str(into["name"])],
                    "tag_id": [tag_id, into_id],
                    "items": [carried, gained],
                },
            )
        return row_to_tag(into), change

    async def delete_tag(self, tag_id: str) -> int:
        """Remove a local tag from every item; answers the logged change."""
        row = await self._require_local_tag(tag_id)
        await guard(self._cache, "delete_tag", item_id=f"tag:{tag_id}", synced=False, is_note=False)
        async with self._cache.transaction():
            carried = await self._cache.delete_tag(tag_id)
            return await self._log_tag_change(
                "delete", tag_id, {"name": [str(row["name"]), None], "items": [carried, []]}
            )

    async def _revert_tag_change(self, change: dict[str, Any], diff: dict[str, Any]) -> None:
        """Undo a logged tag rename, merge or delete, refusing when it would clobber later work.

        A deleted or merged tag comes back with its id on the items it was on that still exist;
        undoing a merge also takes the target off the items that only had it from the merge.
        """
        tag_id = str(change["item_id"]).removeprefix("tag:")
        old_name, new_name = diff["name"]
        if change["op"] == "rename_tag":
            row = await self._cache.get_tag_row(tag_id)
            if row is None or row["name"] != new_name:
                raise ConflictError(f"tag #{new_name} changed since; rename it by hand")
            await self._require_free_tag_name(old_name)
            await self._cache.rename_tag(tag_id, old_name)
            return
        if await self._cache.get_tag_row(tag_id) is not None:
            raise ConflictError(f"tag #{old_name} exists again; change it by hand")
        await self._require_free_tag_name(old_name)
        carried, gained = diff["items"]
        if change["op"] == "delete_tag":
            await self._cache.restore_tag(tag_id, old_name, carried)
            return
        into_id = diff["tag_id"][1]
        if await self._cache.get_tag_row(into_id) is None:
            raise ConflictError(f"tag #{new_name} was deleted since; tag the items by hand")
        await self._cache.restore_tag(tag_id, old_name, carried, taken_from=(into_id, gained))

    async def _require_free_tag_name(self, name: str) -> None:
        if await self._cache.get_tag_by_name(name) is not None:
            raise ConflictError(f"another tag is named #{name} now; rename or merge it by hand")

    async def _log_tag_change(self, action: str, tag_id: str, diff: dict[str, Any]) -> int:
        """One Activity entry for the whole tag change, not one per item that carries the tag.

        ``name`` holds the tag's name before and after; a delete or merge also keeps ``items``
        (the items that carried the tag, then those that gained the merge target) and a merge
        ``tag_id`` (this tag, then the target), so the change can be undone. Tag changes are not
        item edits, so the review queue leaves them out.
        """
        actor = current_actor()
        return await self._cache.record_item_change(
            item_id=f"tag:{tag_id}",
            op=f"{action}_tag",
            actor_prefix=actor.prefix if actor else "system",
            actor_label=actor.label if actor else "system",
            request_id=current_request_id(),
            by_agent=is_agent(actor),
            diff=diff,
        )

    async def create_tag(self, name: str) -> tuple[Tag, bool]:
        """Create an unused local tag; returns (tag, created), created False if it existed."""
        clean = normalize_tag_name(name)
        existed = await self._cache.get_tag_by_name(clean) is not None
        return await self._get_or_create_tag(clean), not existed
