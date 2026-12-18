"""Creating and editing items: fields, archive, snooze, project, tags, parent and dependencies."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._change_log import mark_replayed
from notesmcp.aggregator._idempotency import (
    _fingerprint,
    validate_idempotency_key,
)
from notesmcp.aggregator._row import (
    replace_tag_ids,
    row_to_item,
)
from notesmcp.aggregator.agent_rules import guard
from notesmcp.aggregator.write_gate import project_for_write
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import (
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import (
    ItemId,
    ProjectId,
    TagId,
    new_item_id,
)
from notesmcp.core.models import (
    LOCAL_SOURCE,
    Item,
    first_line,
    normalize_tag_name,
    normalize_tag_names,
    validate_body,
    validate_title,
)
from notesmcp.core.recurrence import parse_rule

if TYPE_CHECKING:
    pass
from notesmcp.aggregator.write_base import WriteBase

logger = logging.getLogger(__name__)


def _instant(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value.astimezone(UTC) if value.tzinfo else value).isoformat()


def _item_request_hash(
    *,
    title: str | None,
    body: str | None,
    project_id: ProjectId | None,
    tags: Iterable[str],
    is_task: bool,
    due_at: datetime | None,
    snoozed_until: datetime | None,
    priority: str | None = None,
    repeat: str | None = None,
) -> str:
    """Fingerprint of an item create; title whitespace, tag case and tag order do not count.

    ``priority`` and ``repeat`` join it only when given, so older stored keys replay as before.
    """
    fields: dict[str, Any] = {
        "title": (title or "").strip(),
        "body": body or "",
        "project_id": str(project_id) if project_id is not None else None,
        "tags": sorted({normalize_tag_name(t) for t in tags}),
        "is_task": is_task,
        "due_at": _instant(due_at),
        "snoozed_until": _instant(snoozed_until),
    }
    if priority is not None:
        fields["priority"] = priority
    if repeat is not None:
        fields["repeat"] = repeat
    return _fingerprint(fields)


def _repeat_key(repeat: str | None, *, is_task: bool) -> str | None:
    """The stored rule for a new item's ``repeat``, checked before anything is written."""
    if repeat is None:
        return None
    if not is_task:
        raise ValidationError(field="repeat", reason="only tasks can repeat; this item is a note")
    return parse_rule(repeat).key()


class ItemWrites(WriteBase):
    """Item writes that change this server's rows only (a synced item refuses them)."""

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
        idempotency_key: str | None = None,
        priority: str | None = None,
        repeat: str | None = None,
    ) -> Item:
        """Store a local item with its priority and repeat; a bad one refuses the whole create."""
        await guard(self._cache, "add_item", item_id="new", synced=False, is_note=not is_task)
        if priority is not None and priority not in PRIORITY_LEVELS:
            raise ValidationError(
                field="priority", reason=f"must be one of {', '.join(PRIORITY_LEVELS)}"
            )
        rule = _repeat_key(repeat, is_task=is_task)
        if idempotency_key is None:
            item = await self._add_item(
                title=title,
                body=body,
                project_id=project_id,
                tags=tags,
                is_task=is_task,
                due_at=due_at,
                snoozed_until=snoozed_until,
            )
            await self._ensure_overlays(str(item.id), priority, rule)
            return item
        key = validate_idempotency_key(idempotency_key)
        tags = tuple(tags)
        request_hash = _item_request_hash(
            title=title,
            body=body,
            project_id=project_id,
            tags=tags,
            is_task=is_task,
            due_at=due_at,
            snoozed_until=snoozed_until,
            priority=priority,
            repeat=rule,
        )
        async with self._lock(LOCAL_SOURCE):
            seen = await self._replayed_target("item", key, request_hash)
            if seen is not None:
                row = await self._cache.get_item_row(seen)
                if row is not None:
                    await self._ensure_overlays(seen, priority, rule)
                    mark_replayed()
                    return await self._enrich(row_to_item(row))
            # One transaction: a crash can never keep the item but lose its key.
            async with self._cache.transaction():
                item = await self._add_item(
                    title=title,
                    body=body,
                    project_id=project_id,
                    tags=tags,
                    is_task=is_task,
                    due_at=due_at,
                    snoozed_until=snoozed_until,
                )
                await self._remember_key("item", key, str(item.id), request_hash)
                await self._ensure_overlays(str(item.id), priority, rule)
            return item

    async def _ensure_overlays(self, item_id: str, priority: str | None, rule: str | None) -> None:
        await self._ensure_priority(item_id, priority)
        if rule is not None and (await self._cache.get_recurrences([item_id])).get(item_id) != rule:
            await self._cache.set_recurrence(item_id, rule)

    async def _ensure_priority(self, item_id: str, level: str | None) -> None:
        """Make ``level`` the item's priority; a no-op when none is asked for or already set."""
        if level is None:
            return
        if (await self._cache.get_priorities([item_id])).get(item_id) != level:
            await self._cache.set_priority(item_id, level)

    async def _add_item(
        self,
        *,
        title: str | None,
        body: str | None,
        project_id: ProjectId | None,
        tags: Iterable[str],
        is_task: bool,
        due_at: datetime | None,
        snoozed_until: datetime | None,
    ) -> Item:
        item = await self._store_new_item(
            title=title,
            body=body,
            project_id=project_id,
            tags=tags,
            is_task=is_task,
            due_at=due_at,
            snoozed_until=snoozed_until,
        )
        await self._body_changed(str(item.id), item.body, op="add_item", source=LOCAL_SOURCE)
        return item

    async def _store_new_item(
        self,
        *,
        title: str | None,
        body: str | None,
        project_id: ProjectId | None,
        tags: Iterable[str],
        is_task: bool,
        due_at: datetime | None,
        snoozed_until: datetime | None,
    ) -> Item:
        """Store a new local item and its tags, without running the body hooks."""
        body = validate_body(body)
        effective_title = validate_title(title or first_line(body))
        target = project_for_write(project_id)
        project_id = ProjectId(target) if target is not None else None
        if project_id is not None:
            proj = await self._cache.get_project_row(str(project_id))
            if proj is None:
                raise NotFoundError(f"project not found: {project_id}")
        if snoozed_until is not None and snoozed_until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")

        tag_ids_list: list[TagId] = []
        for t in normalize_tag_names(tags):
            tag = await self._get_or_create_tag(t)
            tag_ids_list.append(tag.id)
        tag_ids = frozenset(tag_ids_list)

        now = self._clock()
        new_id = new_item_id()
        await self._cache.upsert_item(
            id=str(new_id),
            source=LOCAL_SOURCE,
            external_id=None,
            title=effective_title,
            body=body,
            is_task=is_task,
            done=False,
            done_at=None,
            due_at=due_at,
            snoozed_until=snoozed_until,
            project_id=str(project_id) if project_id is not None else None,
            assigned_to_me=False,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        for tid in tag_ids:
            await self._cache.add_item_tag(item_id=str(new_id), tag_id=str(tid))
        row = await self._read_back(str(new_id), "immediately after create")
        item = row_to_item(row)
        return replace_tag_ids(item, tag_ids)

    async def duplicate_item(self, item_id: ItemId | str, *, title_suffix: str = " (copy)") -> Item:
        """Clone an item's editable fields into a fresh LOCAL item.

        Cross-source items are copied to local (the source stays untouched);
        the caller gets a workspace they own outright. Not copied: done state,
        due_at, snoozed_until, dependencies, links.
        """
        source_row = await self._cache.get_item_row(str(item_id))
        if source_row is None:
            raise NotFoundError(f"item not found: {item_id}")
        tag_names = (await self._cache.get_tag_names_for_items([str(item_id)])).get(
            str(item_id), []
        )
        pid = source_row.get("project_id")
        return await self.add_item(
            title=(str(source_row.get("title") or "")) + title_suffix,
            body=str(source_row.get("body") or ""),
            project_id=ProjectId(str(pid)) if pid else None,
            tags=tag_names,
            is_task=bool(source_row.get("is_task")),
        )

    async def update_item(
        self,
        item_id: ItemId | str,
        *,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        """Edit user-editable fields on a local item.

        The read-merge-write runs under the local write lock, so concurrent edits to different
        fields all land; ``expected_updated_at`` additionally rejects an edit made against a
        stale read with ``ConflictError``.
        """
        iid = str(item_id)

        async def build(row: dict[str, Any]) -> dict[str, Any]:
            fields: dict[str, Any] = {
                "title": row["title"] if title is None else validate_title(str(title))
            }
            if body is not None:
                fields["body"] = validate_body(body)
            if is_task is not None:
                fields["is_task"] = is_task
            return fields

        updated = await self._edit_local(iid, expected_updated_at, build, op="update_item")
        if body is not None:
            await self._body_changed(iid, body, op="update_item", source=LOCAL_SOURCE)
        return await self._enrich(row_to_item(updated))

    async def archive_item(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> None:
        async def build(_row: dict[str, Any]) -> dict[str, Any]:
            return {"archived": True}

        await self._edit_local(item_id, expected_updated_at, build, op="archive_item")

    async def restore_item(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> None:
        """Undo ``archive_item``."""

        async def build(_row: dict[str, Any]) -> dict[str, Any]:
            return {"archived": False}

        await self._edit_local(item_id, expected_updated_at, build, op="restore_item")

    async def snooze(
        self, item_id: ItemId, until: datetime, *, expected_updated_at: datetime | None = None
    ) -> Item:
        if until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")

        async def build(_row: dict[str, Any]) -> dict[str, Any]:
            return {"snoozed_until": until.isoformat()}

        return await self._enrich(
            row_to_item(await self._edit_local(item_id, expected_updated_at, build, op="snooze"))
        )

    async def unsnooze(
        self, item_id: ItemId | str, *, expected_updated_at: datetime | None = None
    ) -> Item:
        """Clear an item's snooze so default reads surface it again."""

        async def build(row: dict[str, Any]) -> dict[str, Any] | None:
            return {"snoozed_until": None} if row.get("snoozed_until") is not None else None

        return await self._enrich(
            row_to_item(await self._edit_local(item_id, expected_updated_at, build, op="unsnooze"))
        )

    async def set_project(self, item_id: ItemId, project_id: ProjectId | None) -> Item:
        async def build(_row: dict[str, Any]) -> dict[str, Any]:
            target = project_for_write(project_id)
            if target is not None and await self._cache.get_project_row(target) is None:
                raise NotFoundError(f"project not found: {target}")
            return {"project_id": target}

        return await self._enrich(
            row_to_item(await self._edit_local(item_id, None, build, op="set_project"))
        )

    async def add_tags(
        self,
        item_id: ItemId,
        names: Iterable[str],
        *,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        async def build(_row: dict[str, Any]) -> dict[str, Any] | None:
            before = await self._tag_set(item_id)
            for n in normalize_tag_names(names):
                tag = await self._get_or_create_tag(n)
                await self._cache.add_item_tag(item_id=str(item_id), tag_id=str(tag.id))
            return {} if await self._tag_set(item_id) != before else None

        return await self._enrich(
            row_to_item(await self._edit_local(item_id, expected_updated_at, build, op="add_tags"))
        )

    async def remove_tags(
        self,
        item_id: ItemId,
        names: Iterable[str],
        *,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        async def build(_row: dict[str, Any]) -> dict[str, Any] | None:
            before = await self._tag_set(item_id)
            for n in names:
                tag_row = await self._cache.get_tag_by_name(normalize_tag_name(n))
                if tag_row is None:
                    continue
                await self._cache.remove_item_tag(item_id=str(item_id), tag_id=str(tag_row["id"]))
            return {} if await self._tag_set(item_id) != before else None

        return await self._enrich(
            row_to_item(
                await self._edit_local(item_id, expected_updated_at, build, op="remove_tags")
            )
        )

    async def add_dependency(
        self,
        blocker_id: ItemId,
        blocked_id: ItemId,
        *,
        expected_updated_at: datetime | None = None,
    ) -> bool:
        # Both items must exist; either being remote is fine for reads but
        # the edge itself is recorded locally and only meaningful for local
        # items. Match ItemService: existence-check both sides.
        blocker = await self._require_item(str(blocker_id), "read")

        async def apply(_blocked: dict[str, Any]) -> bool:
            if not bool(blocker["is_task"]):
                raise ValidationError(
                    field="blocker_id",
                    reason="A note cannot block a task because a note can never be marked done. "
                    "Turn it into a task first.",
                )
            return await self._cache.add_dependency(
                blocker_id=str(blocker_id), blocked_id=str(blocked_id)
            )

        # The edge is kept only on this server, so the synced-item hold rule does not apply.
        return await self._gated(
            str(blocked_id),
            "add_dependency",
            apply,
            local_only=True,
            expected_updated_at=expected_updated_at,
        )

    async def set_parent(self, item_id: ItemId, parent_id: ItemId | None) -> bool:
        """Set or clear an item's parent; False when it already had that parent.

        Rejects self-parenting and parent cycles.
        """

        async def apply(_row: dict[str, Any]) -> bool:
            await self.check_parent(item_id, parent_id)
            return await self._cache.set_item_parent(
                item_id=str(item_id), parent_id=str(parent_id) if parent_id else None
            )

        # Under the one local lock, two re-parents cannot both pass the cycle check.
        return await self._gated(str(item_id), "set_parent", apply, local_only=True)

    async def check_parent(self, item_id: ItemId, parent_id: ItemId | None) -> None:
        """Raise unless ``parent_id`` can become ``item_id``'s parent; changes nothing."""
        if await self._cache.get_item_row(str(item_id)) is None:
            raise NotFoundError(f"item not found: {item_id}")
        if parent_id is not None:
            if str(parent_id) == str(item_id):
                raise ValidationError(field="parent_id", reason="an item cannot be its own parent")
            if await self._cache.get_item_row(str(parent_id)) is None:
                raise NotFoundError(f"item not found: {parent_id}")
            # A cycle exists when this item is already one of the new parent's ancestors.
            if await self._cache.is_self_or_ancestor(
                candidate_id=str(item_id), item_id=str(parent_id)
            ):
                raise ValidationError(
                    field="parent_id", reason="parent would create a cycle in the hierarchy"
                )

    async def remove_dependency(
        self,
        blocker_id: ItemId,
        blocked_id: ItemId,
        *,
        expected_updated_at: datetime | None = None,
    ) -> bool:

        async def apply(_blocked: dict[str, Any]) -> bool:
            return await self._cache.remove_dependency(
                blocker_id=str(blocker_id), blocked_id=str(blocked_id)
            )

        return await self._gated(
            str(blocked_id),
            "remove_dependency",
            apply,
            local_only=True,
            expected_updated_at=expected_updated_at,
        )
