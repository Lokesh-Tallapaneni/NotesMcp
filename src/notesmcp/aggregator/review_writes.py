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
from notesmcp.aggregator.caller_cache import CallerCache
from notesmcp.core.errors import (
    AlreadyReviewedError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from notesmcp.core.models import Item


# Which value of a diff's [before, after] pair a review sets or expects.
_BEFORE, _AFTER = 0, 1
_TAG_OPS = frozenset({"rename_tag", "merge_tag", "delete_tag"})


def _refuse_if_superseded(change: dict[str, Any], doing: str) -> None:
    """A later agent change on the item was kept (by hand or by the owner's rule): comparing
    values alone could let this review overwrite that kept work, so it is refused."""
    if change.get("superseded"):
        raise ConflictError(
            f"a later change to this item was kept, so this one cannot {doing}; "
            "change the item by hand instead"
        )


class ReviewWrites(CallerCache):
    """Change review, mixed into ``WritesCollaborator`` (its cache, clock and locks)."""

    _review_lock: asyncio.Lock
    _clock: Callable[[], datetime]

    if TYPE_CHECKING:  # the item writes a revert replays, provided by the collaborator

        async def _revert_tag_change(
            self, change: dict[str, Any], diff: dict[str, Any]
        ) -> None: ...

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

    async def restore_change(self, change_id: int, was: str | None = None) -> None:
        """Return a reviewed change to Review; an undone one is applied again first. ``was`` is the
        review the caller means to take back: refused when the change has another one by now."""
        async with self._review_lock:
            await self._restore_change(change_id, was)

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
        _refuse_if_superseded(change, "undo")
        if str(change["op"]) in _TAG_OPS:
            # Local only, so the undo and its mark land together: a crash between them would
            # leave the change offered for an undo that already happened.
            async with self._cache.transaction():
                await self._revert_tag_change(change, diff)
                await self._cache.mark_change_reviewed(change_id, "reverted")
            return
        if "__created__" in diff:
            await self.archive_item(item_id)
        else:
            await self._require_side(item_id, diff, _AFTER, "revert it by hand")
            await self._apply_side(item_id, diff, _BEFORE)
        await self._cache.mark_change_reviewed(change_id, "reverted")

    async def _restore_change(self, change_id: int, was: str | None) -> None:
        """Take back a review, so the change waits in Review once more. A kept change is still in
        place, so only its mark goes. An undone one is applied again: refused unless the item still
        holds the values the Undo put back (nobody edited it since)."""
        change = await self._cache.get_change(change_id)
        if change is None:
            raise NotFoundError(f"change not found: {change_id}")
        ensure_may_review(change)
        state = change["review_state"]
        if was is not None and state is not None and state != was:
            raise AlreadyReviewedError("this change was reviewed again meanwhile")
        if state == "accepted":
            gone = await self._cache.get_item_row(str(change["item_id"])) is None
            if gone and str(change["op"]) not in _TAG_OPS:
                raise NotFoundError(f"item not found: {change['item_id']}")
            if not await self._cache.mark_change_unreviewed(change_id, "accepted"):
                raise AlreadyReviewedError("this change was reviewed again meanwhile")
            return
        if state != "reverted":
            raise ConflictError("only a kept or undone change can be put back")
        diff = json.loads(change["diff"]) if change["diff"] else None
        if not diff:
            raise ValidationError(field="change", reason="this change cannot be put back")
        if str(change["op"]) in _TAG_OPS:
            raise ConflictError("an undone tag change is not put back; make it again on Tags")
        _refuse_if_superseded(change, "put back")
        item_id = ItemId(str(change["item_id"]))
        if "__created__" in diff:
            await self.restore_item(item_id)
        else:
            await self._require_side(item_id, diff, _BEFORE, "put it back by hand")
            await self._apply_side(item_id, diff, _AFTER)
        if not await self._cache.mark_change_unreviewed(change_id, "reverted"):
            raise AlreadyReviewedError("this change was reviewed again meanwhile")

    async def _require_side(
        self, item_id: ItemId, diff: dict[str, Any], side: int, by_hand: str
    ) -> None:
        """Refuse unless every field the change touched still holds its ``side`` value, so an
        Undo (or putting one back) never clobbers later work."""
        from notesmcp.aggregator._change_log import OVERLAY_FIELDS, _item_state

        overlays = tuple(f for f in OVERLAY_FIELDS if f in diff)
        current = await _item_state(self, str(item_id), overlays)
        if current is None:
            raise NotFoundError(f"item not found: {item_id}")
        for field, values in diff.items():
            held, want = current.get(field), values[side]
            if field == "tags":  # a tag set: the order names come back in means nothing
                held, want = set(held or ()), set(want or ())
            elif field == "snoozed_until":  # as _apply_side writes it: one that ran out is none
                held, want = self._live_snooze(held), self._live_snooze(want)
            if held != want:
                raise ConflictError(f"{field} changed since this edit; {by_hand}")

    def _live_snooze(self, value: str | None) -> datetime | None:
        """A snooze as an instant, or None when there is none or it has run out."""
        until = iso_to_dt(value)
        return until if until is not None and until > self._clock() else None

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

    async def _apply_side(self, item_id: ItemId, diff: dict[str, Any], side: int) -> None:
        """Set every field the change touched to its ``side`` value: before it (an Undo) or
        after it (putting an Undo back)."""
        core = {k: diff[k][side] for k in ("title", "body", "is_task") if k in diff}
        if core:
            await self.update_item(item_id, **core)
        if "due_at" in diff:
            await self.set_due(item_id, iso_to_dt(diff["due_at"][side]))
        if "done" in diff:
            if diff["done"][side]:
                await self.mark_done(item_id, force=True)
            else:
                await self.mark_undone(item_id)
        if "archived" in diff:
            if diff["archived"][side]:
                await self.archive_item(item_id)
            else:
                await self.restore_item(item_id)
        if "project_id" in diff:
            project = diff["project_id"][side]
            await self.set_project(item_id, ProjectId(project) if project else None)
        if "snoozed_until" in diff:
            restored = self._live_snooze(diff["snoozed_until"][side])
            # A snooze that has run out since is the same as none: it cannot be set again.
            if restored is not None:
                await self.snooze(item_id, restored)
            else:
                await self.unsnooze(item_id)
        if "tags" in diff:
            wanted, other = set(diff["tags"][side]), set(diff["tags"][1 - side])
            if wanted - other:
                await self.add_tags(item_id, sorted(wanted - other))
            if other - wanted:
                await self.remove_tags(item_id, sorted(other - wanted))
        await self._apply_overlay_side(item_id, diff, side)

    async def _apply_overlay_side(self, item_id: ItemId, diff: dict[str, Any], side: int) -> None:
        if "pinned" in diff:
            await (self.pin_item if diff["pinned"][side] else self.unpin_item)(item_id)
        if "priority" in diff:
            await self.set_priority(item_id, diff["priority"][side])
        if "plan" in diff:
            # A plan day that has passed since is set as is: past plans roll over to today.
            plan = diff["plan"][side]
            day = str(plan["day"]) if plan else None
            await self.set_plan(item_id, day, evening=bool(plan and plan["evening"]))
        if "repeat" in diff:
            await self.set_repeat(item_id, diff["repeat"][side])
