"""Bulk item mutations — per-item snooze/archive/tag with skip reporting."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from notesmcp.core import limits
from notesmcp.core.clock import Clock
from notesmcp.core.errors import (
    BlockedByDependenciesError,
    NotConfiguredError,
    NotesMCPError,
    RateLimitFloorReached,
    ReadOnlyError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery
from notesmcp.security.scope import guard_methods

if TYPE_CHECKING:
    from notesmcp.aggregator.events import EventBus
    from notesmcp.aggregator.views import ViewsCollaborator
    from notesmcp.aggregator.writes import WritesCollaborator


# Bulk-op response shapes — see bulk_snooze / bulk_archive / bulk_tag.
BULK_SKIPPED_REPORT_CAP = 50
MAX_BULK_LIMIT = limits.MAX_BULK_IDS
# A batch stops starting items after this long and reports the rest skipped, so a long run of
# provider calls answers before a client gives up on the request; the caller runs it again.
BULK_TIME_BUDGET = timedelta(seconds=50)
TIME_BUDGET_REASON = "time_budget"
_SKIP_REASONS: dict[type[Exception], str] = {
    ReadOnlyError: "read_only",
    BlockedByDependenciesError: "blocked",
}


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
    applied_ids: tuple[str, ...] = ()


@guard_methods(needed="write")
class BulkCollaborator:
    """Bulk snooze / archive / tag over ItemQuery matches with per-item skip reporting."""

    def __init__(
        self,
        *,
        clock: Clock,
        views: ViewsCollaborator,
        writes: WritesCollaborator,
        events: EventBus,
    ) -> None:
        self._events = events
        self._clock = clock
        self._views = views
        self._writes = writes

    async def bulk_snooze(
        self,
        *,
        query: ItemQuery,
        until: datetime,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Snooze every item matching `query` until `until`. Skips read-only items per-item.

        Per-item, not all-or-nothing: an item that fails is skipped with its reason.
        """

        if until <= self._clock():
            raise ValidationError(field="until", reason="must be in the future")

        async def op(item_id: ItemId) -> None:
            await self._writes.snooze(item_id, until)

        return await self._run_bulk(query, op, source=source, limit=limit)

    async def bulk_complete(
        self,
        *,
        query: ItemQuery,
        force: bool = False,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Mark every matching task done; notes and tasks blocked by open blockers are skipped."""

        async def op(item_id: ItemId) -> None:
            await self._writes.mark_done(item_id, force=force)

        return await self._run_bulk(
            query,
            op,
            source=source,
            limit=limit,
            ineligible=lambda item: None if item.is_task else "not_a_task",
        )

    async def bulk_move(
        self,
        *,
        query: ItemQuery,
        project_id: ProjectId | None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Move every matching item to ``project_id`` (``None`` returns them to the inbox)."""

        async def op(item_id: ItemId) -> None:
            await self._writes.set_project(item_id, project_id)

        return await self._run_bulk(query, op, source=source, limit=limit)

    async def bulk_set_due(
        self,
        *,
        query: ItemQuery,
        due: datetime | None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Set (or clear, with ``None``) the due date of every matching item."""

        async def op(item_id: ItemId) -> None:
            await self._writes.set_due(item_id, due)

        return await self._run_bulk(query, op, source=source, limit=limit)

    async def bulk_archive(
        self, *, query: ItemQuery, source: str | None = None, limit: int | None = None
    ) -> BulkResult:
        """Archive every item matching `query`. Skips read-only items per-item.

        Per-item, not all-or-nothing: an item that fails is skipped with its reason.
        """

        async def op(item_id: ItemId) -> None:
            await self._writes.archive_item(item_id)

        return await self._run_bulk(query, op, source=source, limit=limit)

    async def bulk_tag(
        self,
        *,
        query: ItemQuery,
        add: tuple[str, ...] = (),
        remove: tuple[str, ...] = (),
        source: str | None = None,
        limit: int | None = None,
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

        return await self._run_bulk(query, op, source=source, limit=limit)

    async def _run_bulk(
        self,
        query: ItemQuery,
        op: Callable[[ItemId], Awaitable[None]],
        *,
        source: str | None = None,
        ineligible: Callable[[Item], str | None] | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Run ``op`` on every match; ``ineligible`` gives the reason to skip an item untried.

        ``limit`` (when the caller set one) takes only the first ``limit`` matches in the query's
        order. Without it every match is taken, and more than ``MAX_BULK_LIMIT`` is refused
        rather than silently cut. Any domain error on one item (a refusal, a provider failure, a
        concurrent change) skips that item and the batch goes on; a source past its rate-limit
        floor or without credentials skips its remaining items untried, and once
        ``BULK_TIME_BUDGET`` is spent every remaining item is skipped as ``time_budget``.
        """
        if limit is not None and not 1 <= limit <= MAX_BULK_LIMIT:
            raise ValidationError(field="limit", reason=f"must be between 1 and {MAX_BULK_LIMIT}")
        t0 = self._clock()
        # The default `ItemQuery.limit=100` would otherwise silently truncate matches;
        # MAX_BULK_LIMIT+1 lets the guard below fire exactly when there are more.
        bulk_query = replace(query, limit=MAX_BULK_LIMIT + 1 if limit is None else limit)
        matches = await self._views.find_items(bulk_query, source=source)
        if len(matches) > MAX_BULK_LIMIT:
            raise ValidationError(
                field="query",
                reason=f"bulk operation exceeds limit ({MAX_BULK_LIMIT}); narrow your filter",
            )
        applied_ids: list[str] = []
        skipped_items: list[BulkSkip] = []
        skipped = 0
        # A source past its rate-limit floor or without credentials refuses the rest of its items.
        stopped: dict[str, str] = {}

        def skip(item: Item, reason: str, source_name: str | None = None) -> None:
            nonlocal skipped
            skipped += 1
            if len(skipped_items) < BULK_SKIPPED_REPORT_CAP:
                skipped_items.append(
                    BulkSkip(item_id=str(item.id), source=source_name or item.source, reason=reason)
                )

        deadline = t0 + BULK_TIME_BUDGET
        with self._events.coalesce_item_changes():
            for item in matches:
                if self._clock() >= deadline:
                    skip(item, TIME_BUDGET_REASON)
                    continue
                reason = ineligible(item) if ineligible is not None else None
                if reason is None:
                    reason = stopped.get(item.source)
                if reason is not None:
                    skip(item, reason)
                    continue
                try:
                    await op(item.id)
                except (RateLimitFloorReached, NotConfiguredError) as e:
                    stopped[item.source] = e.code
                    skip(item, e.code)
                    continue
                except NotesMCPError as e:
                    # One item's refusal or provider failure skips it; the batch goes on.
                    source_name = e.source if isinstance(e, ReadOnlyError) else None
                    skip(item, _SKIP_REASONS.get(type(e), e.code), source_name)
                    continue
                applied_ids.append(str(item.id))
        duration_ms = int((self._clock() - t0).total_seconds() * 1000)
        return BulkResult(
            matched=len(matches),
            applied=len(applied_ids),
            skipped=skipped,
            skipped_items=tuple(skipped_items),
            duration_ms=duration_ms,
            applied_ids=tuple(applied_ids),
        )


__all__ = [
    "BULK_SKIPPED_REPORT_CAP",
    "BULK_TIME_BUDGET",
    "MAX_BULK_LIMIT",
    "TIME_BUDGET_REASON",
    "BulkCollaborator",
    "BulkResult",
    "BulkSkip",
]
