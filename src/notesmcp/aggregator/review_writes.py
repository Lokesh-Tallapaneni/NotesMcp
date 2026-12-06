"""Accepting and reverting the changes an agent made."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._row import iso_to_dt
from notesmcp.aggregator.agent_rules import ensure_may_review
from notesmcp.core.errors import (
    AlreadyReviewedError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.core.models import Item


class ReviewWrites:
    """Change review, mixed into ``WritesCollaborator`` (its cache, clock and locks)."""

    _cache: UnifiedCache
    _review_lock: asyncio.Lock
    _clock: Callable[[], datetime]

    if TYPE_CHECKING:  # the item writes a revert replays, provided by the collaborator

        async def update_item(
            self,
            item_id: ItemId | str,
            *,
            title: str | None = None,
            body: str | None = None,
            is_task: bool | None = None,
            expected_updated_at: datetime | None = None,
        ) -> Item: ...

        async def set_due(self, item_id: ItemId, due: datetime | None) -> Item: ...

        async def mark_done(
            self,
            item_id: ItemId,
            *,
            force: bool = False,
            expected_updated_at: datetime | None = None,
        ) -> Item: ...

        async def mark_undone(
            self, item_id: ItemId, *, expected_updated_at: datetime | None = None
        ) -> Item: ...

        async def archive_item(
            self, item_id: ItemId, *, expected_updated_at: datetime | None = None
        ) -> None: ...

        async def restore_item(
            self, item_id: ItemId, *, expected_updated_at: datetime | None = None
        ) -> None: ...

        async def set_project(self, item_id: ItemId, project_id: ProjectId | None) -> Item: ...

        async def snooze(
            self, item_id: ItemId, until: datetime, *, expected_updated_at: datetime | None = None
        ) -> Item: ...

        async def unsnooze(
            self, item_id: ItemId | str, *, expected_updated_at: datetime | None = None
        ) -> Item: ...

        async def add_tags(
            self,
            item_id: ItemId,
            names: Iterable[str],
            *,
            expected_updated_at: datetime | None = None,
        ) -> Item: ...

        async def remove_tags(
            self,
            item_id: ItemId,
            names: Iterable[str],
            *,
            expected_updated_at: datetime | None = None,
        ) -> Item: ...

        async def pin_item(self, item_id: ItemId | str) -> None: ...

        async def unpin_item(self, item_id: ItemId | str) -> None: ...

        async def set_priority(self, item_id: ItemId | str, level: str | None) -> None: ...

        async def set_plan(
            self, item_id: ItemId | str, day: str | None, *, evening: bool = False
        ) -> None: ...

        async def set_repeat(self, item_id: ItemId | str, rule: str | None) -> None: ...

    async def revert_change(self, change_id: int) -> None:
        """Undo one logged change; reviews run one at a time so a change is never applied twice."""
        async with self._review_lock:
            await self._revert_change(change_id)

    async def accept_change(self, change_id: int) -> None:
        """Mark an agent's change as seen and kept."""
        async with self._review_lock:
            await self._accept_change(change_id)

    async def _revert_change(self, change_id: int) -> None:
        """Undo one logged change by restoring the values it replaced.

        Refused when the item no longer holds the values the change produced (someone edited it
        since), so a revert can never clobber later work.
        """
        change = await self._cache.get_change(change_id)
        if change is None:
            raise NotFoundError(f"change not found: {change_id}")
        ensure_may_review(change)
        if change["reviewed_at"] is not None:
            raise AlreadyReviewedError("this change was already reviewed")
        diff = json.loads(change["diff"]) if change["diff"] else None
        if not diff:
            raise ValidationError(field="change", reason="this change cannot be reverted")
        item_id = ItemId(str(change["item_id"]))
        if "__created__" in diff:
            await self.archive_item(item_id)
        else:
            from notesmcp.aggregator._change_log import OVERLAY_FIELDS, _item_state

            overlays = tuple(f for f in OVERLAY_FIELDS if f in diff)
            current = await _item_state(self, str(item_id), overlays)
            if current is None:
                raise NotFoundError(f"item not found: {item_id}")
            for field, (_, new) in diff.items():
                held = current.get(field)
                if field == "tags":  # a tag set: the order names come back in means nothing
                    held, new = set(held or ()), set(new or ())
                if held != new:
                    raise ConflictError(f"{field} changed since this edit; revert it by hand")
            await self._apply_inverse(item_id, diff)
        await self._cache.mark_change_reviewed(change_id, "reverted")

    async def _accept_change(self, change_id: int) -> None:
        change = await self._cache.get_change(change_id)
        if change is None:
            raise NotFoundError(f"change not found: {change_id}")
        ensure_may_review(change)
        if str(change["op"]).startswith("refused:") or not change["diff"]:
            raise ConflictError(
                "this entry records a refused request, not a queued change; nothing to accept"
            )
        if not await self._cache.mark_change_reviewed(change_id, "accepted"):
            raise AlreadyReviewedError("this change was already reviewed")

    async def _apply_inverse(self, item_id: ItemId, diff: dict[str, Any]) -> None:
        core = {k: diff[k][0] for k in ("title", "body", "is_task") if k in diff}
        if core:
            await self.update_item(item_id, **core)
        if "due_at" in diff:
            old = diff["due_at"][0]
            await self.set_due(item_id, iso_to_dt(old))
        if "done" in diff:
            if diff["done"][0]:
                await self.mark_done(item_id, force=True)
            else:
                await self.mark_undone(item_id)
        if "archived" in diff:
            if diff["archived"][0]:
                await self.archive_item(item_id)
            else:
                await self.restore_item(item_id)
        if "project_id" in diff:
            old_project = diff["project_id"][0]
            await self.set_project(item_id, ProjectId(old_project) if old_project else None)
        if "snoozed_until" in diff:
            old_snooze = diff["snoozed_until"][0]
            restored = iso_to_dt(old_snooze)
            # A snooze that has run out since is the same as none: it cannot be set again.
            if restored is not None and restored > self._clock():
                await self.snooze(item_id, restored)
            else:
                await self.unsnooze(item_id)
        if "tags" in diff:
            old_tags, new_tags = set(diff["tags"][0]), set(diff["tags"][1])
            if old_tags - new_tags:
                await self.add_tags(item_id, sorted(old_tags - new_tags))
            if new_tags - old_tags:
                await self.remove_tags(item_id, sorted(new_tags - old_tags))
        await self._apply_overlay_inverse(item_id, diff)

    async def _apply_overlay_inverse(self, item_id: ItemId, diff: dict[str, Any]) -> None:
        if "pinned" in diff:
            await (self.pin_item if diff["pinned"][0] else self.unpin_item)(item_id)
        if "priority" in diff:
            await self.set_priority(item_id, diff["priority"][0])
        if "plan" in diff:
            # A plan day that has passed since is restored as is: past plans roll over to today.
            old_plan = diff["plan"][0]
            day = str(old_plan["day"]) if old_plan else None
            await self.set_plan(item_id, day, evening=bool(old_plan and old_plan["evening"]))
        if "repeat" in diff:
            await self.set_repeat(item_id, diff["repeat"][0])
