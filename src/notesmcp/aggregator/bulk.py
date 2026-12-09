"""Bulk item changes: one action on items picked by id or by a query, with a result per item."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.core import limits
from notesmcp.core.clock import Clock
from notesmcp.core.errors import (
    NotConfiguredError,
    NotesMCPError,
    RateLimitFloorReached,
    ReadOnlyError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery, normalize_tag_names
from notesmcp.security.scope import guard_methods

if TYPE_CHECKING:
    from notesmcp.aggregator.events import EventBus
    from notesmcp.aggregator.views import ViewsCollaborator
    from notesmcp.aggregator.writes import WritesCollaborator


MAX_BULK_LIMIT = limits.MAX_BULK_IDS
# A batch stops starting items after this long and reports the rest as not changed, so a long run
# of provider calls answers before a client gives up on the request; the caller runs it again.
BULK_TIME_BUDGET = timedelta(seconds=50)
TIME_BUDGET_REASON = "time_budget"
_REASON_MESSAGES: dict[str, str] = {
    TIME_BUDGET_REASON: "Not tried: the batch ran out of time. Run it again for the rest.",
    "not_a_task": "Only a task can be completed or reopened.",
    "not_found": "No item has this id.",
}


@dataclass(frozen=True, slots=True)
class BulkItemResult:
    """What happened to one item: changed (with its value before) or not (with why)."""

    item_id: str
    source: str
    ok: bool
    error: str | None = None
    message: str | None = None
    # The refusal's structured context (a record's rule breaks, the records still using it).
    details: dict[str, Any] | None = None
    # The changed field's value before the change, so a caller can put it back.
    previous: dict[str, Any] | None = None
    # Completing a repeating task: when the copy it made is due (ISO).
    next_due: str | None = None


@dataclass(frozen=True, slots=True)
class BulkResult:
    """Outcome of a bulk_* operation. applied + skipped == matched == len(results)."""

    matched: int
    applied: int
    skipped: int
    duration_ms: int
    results: tuple[BulkItemResult, ...]


_Op = Callable[[ItemId], Awaitable[object]]
_Previous = Callable[[Item], dict[str, Any]]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _only_tasks(item: Item) -> str | None:
    return None if item.is_task else "not_a_task"


@guard_methods(needed="write")
class BulkCollaborator:
    """One action across many items, each changed or skipped on its own."""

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
        until: datetime,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Snooze every picked item until ``until``."""
        if until <= self._clock():
            raise ValidationError(field="until", reason="must be in the future")

        async def op(item_id: ItemId) -> object:
            return await self._writes.snooze(item_id, until)

        return await self._run_bulk(
            op,
            lambda item: {"snoozed_until": _iso(item.snoozed_until)},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
        )

    async def bulk_wake(
        self,
        *,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Clear the snooze of every picked item."""
        return await self._run_bulk(
            self._writes.unsnooze,
            lambda item: {"snoozed_until": _iso(item.snoozed_until)},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
        )

    async def bulk_complete(
        self,
        *,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        force: bool = False,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Mark every picked task done; notes and tasks with open blockers are not changed.

        A repeating task's result says when the copy its completion made is due.
        """
        next_due: dict[str, str] = {}

        async def op(item_id: ItemId) -> object:
            done = await self._writes.mark_done(item_id, force=force)
            due = await self._writes.next_copy_due(item_id)
            if due is not None:
                next_due[str(item_id)] = due
            return done

        result = await self._run_bulk(
            op,
            lambda item: {"done": item.done},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
            ineligible=_only_tasks,
        )
        return replace(
            result,
            results=tuple(
                replace(r, next_due=next_due.get(r.item_id)) if r.ok else r for r in result.results
            ),
        )

    async def bulk_reopen(
        self,
        *,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Reopen every picked task."""
        return await self._run_bulk(
            self._writes.mark_undone,
            lambda item: {"done": item.done},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
            ineligible=_only_tasks,
        )

    async def bulk_move(
        self,
        *,
        project_id: ProjectId | None,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Move every picked item to ``project_id`` (``None`` returns them to the inbox)."""
        # Checked once: a missing project would fail every item alike.
        if project_id is not None:
            await self._writes.get_project(project_id)

        async def op(item_id: ItemId) -> object:
            return await self._writes.set_project(item_id, project_id)

        return await self._run_bulk(
            op,
            lambda item: {"project_id": str(item.project_id) if item.project_id else None},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
        )

    async def bulk_set_due(
        self,
        *,
        due: datetime | None,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Set (or clear, with ``None``) the due date of every picked item."""

        async def op(item_id: ItemId) -> object:
            return await self._writes.set_due(item_id, due)

        return await self._run_bulk(
            op,
            lambda item: {"due": _iso(item.due_at)},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
        )

    async def bulk_archive(
        self,
        *,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Archive every picked item."""
        return await self._run_bulk(
            self._writes.archive_item,
            lambda item: {"archived": item.archived},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
        )

    async def bulk_restore(
        self,
        *,
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Bring every picked item back from the archive."""
        return await self._run_bulk(
            self._writes.restore_item,
            lambda item: {"archived": item.archived},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
        )

    async def bulk_tag(
        self,
        *,
        add: tuple[str, ...] = (),
        remove: tuple[str, ...] = (),
        query: ItemQuery | None = None,
        ids: Sequence[str] | None = None,
        source: str | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Add and remove tag names on every picked item; ``previous`` is its tag names before."""
        if not add and not remove:
            raise ValidationError(field="tags", reason="must specify add or remove")
        # Checked once: a bad name would fail every item alike.
        normalize_tag_names([*add, *remove])
        names = {str(t.id): t.name for t in await self._views.list_tags()}

        async def op(item_id: ItemId) -> object:
            if add:
                await self._writes.add_tags(item_id, add)
            if remove:
                await self._writes.remove_tags(item_id, remove)
            return None

        return await self._run_bulk(
            op,
            lambda item: {"tags": sorted(names[str(t)] for t in item.tag_ids if str(t) in names)},
            query=query,
            ids=ids,
            source=source,
            limit=limit,
        )

    async def _picked(
        self,
        query: ItemQuery | None,
        ids: Sequence[str] | None,
        source: str | None,
        limit: int | None,
    ) -> tuple[list[Item], list[str]]:
        """The items to change and the asked-for ids that name no item."""
        if (query is None) == (ids is None):
            raise ValidationError(field="ids", reason="send exactly one of ids or query")
        if ids is not None:
            wanted = list(dict.fromkeys(ids))
            if not wanted:
                raise ValidationError(field="ids", reason="must name at least one item")
            if len(wanted) > MAX_BULK_LIMIT:
                raise ValidationError(field="ids", reason=f"at most {MAX_BULK_LIMIT} ids")
            found = await self._views.items_by_ids(wanted)
            if source is not None:
                found = [i for i in found if i.source == source]
            seen = {str(i.id) for i in found}
            return found, [i for i in wanted if i not in seen]
        assert query is not None
        if limit is not None and not 1 <= limit <= MAX_BULK_LIMIT:
            raise ValidationError(field="limit", reason=f"must be between 1 and {MAX_BULK_LIMIT}")
        # The default ItemQuery.limit would cut the matches silently; MAX_BULK_LIMIT+1 lets the
        # guard below fire exactly when there are more.
        bulk_query = replace(query, limit=MAX_BULK_LIMIT + 1 if limit is None else limit)
        matches = await self._views.find_items(bulk_query, source=source)
        if len(matches) > MAX_BULK_LIMIT:
            raise ValidationError(
                field="query",
                reason=f"bulk operation exceeds limit ({MAX_BULK_LIMIT}); narrow your filter",
            )
        return matches, []

    async def _run_bulk(
        self,
        op: _Op,
        previous: _Previous,
        *,
        query: ItemQuery | None,
        ids: Sequence[str] | None,
        source: str | None = None,
        ineligible: Callable[[Item], str | None] | None = None,
        limit: int | None = None,
    ) -> BulkResult:
        """Run ``op`` on every picked item; ``ineligible`` gives the reason to leave one untried.

        Any domain error on one item (a refusal, a provider failure, a concurrent change) leaves
        that item unchanged and the batch goes on; a source past its rate-limit floor or without
        credentials leaves its remaining items untried, and once ``BULK_TIME_BUDGET`` is spent
        every remaining item is reported as ``time_budget``.
        """
        t0 = self._clock()
        matches, missing = await self._picked(query, ids, source, limit)
        results: list[BulkItemResult] = []
        stopped: dict[str, NotesMCPError] = {}

        def skip(item: Item, code: str, message: str, source_name: str | None = None) -> None:
            results.append(
                BulkItemResult(
                    item_id=str(item.id),
                    source=source_name or item.source,
                    ok=False,
                    error=code,
                    message=message,
                )
            )

        deadline = t0 + BULK_TIME_BUDGET
        with self._events.coalesce_item_changes():
            for item in matches:
                if self._clock() >= deadline:
                    skip(item, TIME_BUDGET_REASON, _REASON_MESSAGES[TIME_BUDGET_REASON])
                    continue
                reason = ineligible(item) if ineligible is not None else None
                if reason is not None:
                    skip(item, reason, _REASON_MESSAGES[reason])
                    continue
                if item.source in stopped:
                    halted = stopped[item.source]
                    skip(item, halted.code, str(halted))
                    continue
                before = previous(item)
                try:
                    await op(item.id)
                except (RateLimitFloorReached, NotConfiguredError) as e:
                    stopped[item.source] = e
                    skip(item, e.code, str(e))
                    continue
                except NotesMCPError as e:
                    # One item's refusal or provider failure leaves it as it was; the batch goes on.
                    source_name = e.source if isinstance(e, ReadOnlyError) else None
                    skip(item, e.code, str(e), source_name)
                    continue
                results.append(
                    BulkItemResult(
                        item_id=str(item.id), source=item.source, ok=True, previous=before
                    )
                )
        results.extend(
            BulkItemResult(
                item_id=i,
                source="",
                ok=False,
                error="not_found",
                message=_REASON_MESSAGES["not_found"],
            )
            for i in missing
        )
        applied = sum(1 for r in results if r.ok)
        return BulkResult(
            matched=len(results),
            applied=applied,
            skipped=len(results) - applied,
            duration_ms=int((self._clock() - t0).total_seconds() * 1000),
            results=tuple(results),
        )


__all__ = [
    "BULK_TIME_BUDGET",
    "MAX_BULK_LIMIT",
    "TIME_BUDGET_REASON",
    "BulkCollaborator",
    "BulkItemResult",
    "BulkResult",
]
