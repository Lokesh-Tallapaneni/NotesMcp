"""Shared scaffolding for SourceProvider.sync() implementations.

Every remote source previously open-coded the same ~25-line skeleton: start a
timer, run the fetch + upsert loop counting rows, translate a small tuple of
retriable exceptions into a failed ``SyncResult``, otherwise return an ok one.
``track_sync`` is an async context manager that owns the timing + outcome
shape so each source's ``sync()`` reduces to the fetch + upsert loop and
updating ``state.upserted`` / ``state.deleted``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from logging import Logger
from typing import TypeVar

import httpx

from notesmcp.core.errors import AdapterError, ConfigError, describe_failure
from notesmcp.providers.contract import SyncResult
from notesmcp.providers.timestamps import ms_since

# Retriable error tuple used by 4 of the 5 remote sources. BlobSource catches
# (AdapterError, OSError) instead — it doesn't speak HTTP through httpx — so it
# passes its own tuple via the ``retriable`` argument.
SYNC_RETRIABLE_ERRORS: tuple[type[BaseException], ...] = (
    AdapterError,
    ConfigError,
    httpx.HTTPError,
)


@dataclass(slots=True)
class _SyncRunState:
    """Mutable state carried through a single ``track_sync`` block.

    The source updates ``upserted``/``deleted`` inside the block; the runner
    populates ``result`` and ``last_error`` on exit so the source can write
    them back to its instance attributes after the context returns.
    """

    upserted: int = 0
    deleted: int = 0
    result: SyncResult = field(
        default_factory=lambda: SyncResult(
            items_upserted=0,
            items_deleted=0,
            duration_ms=0,
            outcome="ok",
        )
    )
    last_error: str | None = None
    # Set by the source when it stopped at its item/time budget with work remaining.
    partial: bool = False
    # Set by the source when it read all it could but some parts refused (one repository).
    skipped: bool = False
    # When the run counts as a sync (last_sync_at): it ended without error and was not cut by its
    # budget, so a cut run stays due and carries on next tick. Set on exit; None otherwise.
    synced_at: datetime | None = None


@asynccontextmanager
async def track_sync(
    source_name: str,
    logger: Logger,
    *,
    retriable: tuple[type[BaseException], ...] = SYNC_RETRIABLE_ERRORS,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> AsyncIterator[_SyncRunState]:
    """Wrap a SourceProvider.sync() body with timing and error translation.

    On exit:
    - if the wrapped block raised an exception in ``retriable``: ``state.result``
      is a failed ``SyncResult`` with the formatted error and the elapsed
      duration, ``state.last_error`` is the formatted message, and the
      exception is swallowed.
    - if the wrapped block completed: ``state.result`` is an ok ``SyncResult``
      with the upserted/deleted counts and elapsed duration; ``state.last_error``
      stays ``None``.
    - any exception not in ``retriable`` propagates unchanged.

    Callers read ``state.result``, ``state.last_error`` and ``state.synced_at`` after the
    ``async with`` block exits and assign them back to instance attributes.
    """
    t0 = datetime.now(UTC)
    state = _SyncRunState()
    try:
        yield state
    except retriable as e:
        # What a page may show: our own errors' sentence, any other only its type. httpx and OS
        # errors carry URLs (signed queries included) and paths; the log below keeps the rest.
        formatted = describe_failure(e, what="sync")
        state.last_error = formatted
        logger.exception("%s sync failed", source_name)
        state.result = SyncResult(
            items_upserted=state.upserted,
            items_deleted=state.deleted,
            duration_ms=ms_since(t0),
            outcome="failed",
            error=formatted,
        )
        return
    state.result = SyncResult(
        items_upserted=state.upserted,
        items_deleted=state.deleted,
        duration_ms=ms_since(t0),
        outcome="partial" if state.partial or state.skipped else "ok",
    )
    if not state.partial:
        state.synced_at = clock()


_T = TypeVar("_T")

# Rows a provider stores in one cache transaction when its API answers with one long list.
SYNC_PAGE = 100


def in_pages(rows: Sequence[_T], size: int = SYNC_PAGE) -> Iterator[Sequence[_T]]:
    """``rows`` in slices of ``size``, so a long listing is stored one transaction a slice."""
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


__all__ = ["SYNC_PAGE", "SYNC_RETRIABLE_ERRORS", "in_pages", "track_sync"]
