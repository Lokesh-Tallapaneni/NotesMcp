"""Bulk item mutations — per-item snooze/archive/tag with skip reporting."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING

from notesmcp.core.clock import Clock
from notesmcp.core.errors import BlockedByDependenciesError, ReadOnlyError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery
from notesmcp.security.scope import guard_methods

if TYPE_CHECKING:
    from notesmcp.aggregator.views import ViewsCollaborator
    from notesmcp.aggregator.writes import WritesCollaborator


# Bulk-op response shapes — see bulk_snooze / bulk_archive / bulk_tag.
BULK_SKIPPED_REPORT_CAP = 50
MAX_BULK_LIMIT = 1000


@dataclass(frozen=True, slots=True)
class BulkSkip:
    """One item that was skipped during a bulk operation."""

    item_id: str
    source: str
    reason: str


@dataclass(frozen=True, slots=True)
class BulkResult:
    """Outcome of a bulk_* operation. applied + skipped == matched."""

    matched: int
    applied: int
    skipped: int
    skipped_items: tuple[BulkSkip, ...]
    duration_ms: int


@guard_methods(needed="write")
class BulkCollaborator:
    """Bulk snooze / archive / tag over ItemQuery matches with per-item skip reporting."""

    def __init__(
        self,
        *,
        clock: Clock,
        views: ViewsCollaborator,
        writes: WritesCollaborator,
    ) -> None:
        self._clock = clock
        self._views = views
        self._writes = writes

    async def bulk_snooze(
        self, *, query: ItemQuery, until: datetime, source: str | None = None
    ) -> BulkResult:
        """Snooze every item matching `query` until `until`. Skips read-only items per-item.

        Per-item, not all-or-nothing: a non-ReadOnlyError on item N propagates after
        items 0..N-1 have already been mutated.
        """

        async def op(item_id: ItemId) -> None:
            await self._writes.snooze(item_id, until)

        return await self._run_bulk(query, op, source=source)

    async def bulk_complete(
        self, *, query: ItemQuery, force: bool = False, source: str | None = None
    ) -> BulkResult:
        """Mark every matching task done; notes and tasks blocked by open blockers are skipped."""

        async def op(item_id: ItemId) -> None:
            await self._writes.mark_done(item_id, force=force)

        return await self._run_bulk(
            query, op, source=source, ineligible=lambda item: None if item.is_task else "not_a_task"
        )

    async def bulk_move(
        self, *, query: ItemQuery, project_id: ProjectId | None, source: str | None = None
    ) -> BulkResult:
        """Move every matching item to ``project_id`` (``None`` returns them to the inbox)."""

        async def op(item_id: ItemId) -> None:
            await self._writes.set_project(item_id, project_id)

        return await self._run_bulk(query, op, source=source)

    async def bulk_set_due(
        self, *, query: ItemQuery, due: datetime | None, source: str | None = None
    ) -> BulkResult:
        """Set (or clear, with ``None``) the due date of every matching item."""

        async def op(item_id: ItemId) -> None:
            await self._writes.set_due(item_id, due)

        return await self._run_bulk(query, op, source=source)

    async def bulk_archive(self, *, query: ItemQuery, source: str | None = None) -> BulkResult:
        """Archive every item matching `query`. Skips read-only items per-item.

        Per-item, not all-or-nothing: a non-ReadOnlyError on item N propagates after
        items 0..N-1 have already been mutated.
        """

        async def op(item_id: ItemId) -> None:
            await self._writes.archive_item(item_id)

        return await self._run_bulk(query, op, source=source)

    async def bulk_tag(
        self,
        *,
        query: ItemQuery,
        add: tuple[str, ...] = (),
        remove: tuple[str, ...] = (),
        source: str | None = None,
    ) -> BulkResult:
        """Apply tag mutations to every item matching `query`. Skips read-only items per-item.

        At least one of `add` / `remove` must be non-empty. Per-item, not all-or-nothing.
        """
        if not add and not remove:
            raise ValidationError(field="tags", reason="must specify add or remove")

        async def op(item_id: ItemId) -> None:
            if add:
                await self._writes.add_tags(item_id, add)
            if remove:
                await self._writes.remove_tags(item_id, remove)

        return await self._run_bulk(query, op, source=source)

    async def _run_bulk(
        self,
        query: ItemQuery,
        op: Callable[[ItemId], Awaitable[None]],
        *,
        source: str | None = None,
        ineligible: Callable[[Item], str | None] | None = None,
    ) -> BulkResult:
        """Run ``op`` on every match; ``ineligible`` gives the reason to skip an item untried."""
        t0 = self._clock()
        # Override the caller's limit: the default `ItemQuery.limit=100` would
        # otherwise silently truncate matches and the bulk op would report
        # success on a partial set. MAX_BULK_LIMIT+1 lets the guard below fire
        # exactly when the user really has more than MAX_BULK_LIMIT matches.
        bulk_query = replace(query, limit=MAX_BULK_LIMIT + 1)
        matches = await self._views.find_items(bulk_query, source=source)
        if len(matches) > MAX_BULK_LIMIT:
            raise ValidationError(
                field="query",
                reason=f"bulk operation exceeds limit ({MAX_BULK_LIMIT}); narrow your filter",
            )
        applied = 0
        skipped = 0
        skipped_items: list[BulkSkip] = []
        for item in matches:
            reason = ineligible(item) if ineligible is not None else None
            if reason is not None:
                skipped += 1
                if len(skipped_items) < BULK_SKIPPED_REPORT_CAP:
                    skipped_items.append(
                        BulkSkip(item_id=str(item.id), source=item.source, reason=reason)
                    )
                continue
            try:
                await op(item.id)
            except ReadOnlyError as e:
                skipped += 1
                if len(skipped_items) < BULK_SKIPPED_REPORT_CAP:
                    skipped_items.append(
                        BulkSkip(item_id=str(item.id), source=e.source, reason="read_only")
                    )
                continue
            except BlockedByDependenciesError:
                skipped += 1
                if len(skipped_items) < BULK_SKIPPED_REPORT_CAP:
                    skipped_items.append(
                        BulkSkip(item_id=str(item.id), source=item.source, reason="blocked")
                    )
                continue
            applied += 1
        duration_ms = int((self._clock() - t0).total_seconds() * 1000)
        return BulkResult(
            matched=len(matches),
            applied=applied,
            skipped=skipped,
            skipped_items=tuple(skipped_items),
            duration_ms=duration_ms,
        )


__all__ = [
    "BULK_SKIPPED_REPORT_CAP",
    "MAX_BULK_LIMIT",
    "BulkCollaborator",
    "BulkResult",
    "BulkSkip",
]
