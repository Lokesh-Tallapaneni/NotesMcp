"""Read snapshots: a read-only view of the database frozen at one moment, on its own connection."""

from __future__ import annotations

import copy
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from notesmcp.storage.contract import Database


class SnapshotMixin:
    """Open a WAL read snapshot beside the shared and writer connections."""

    if TYPE_CHECKING:
        _db: Database

    @asynccontextmanager
    async def read_snapshot(self) -> AsyncIterator[Self]:
        """This cache reading one point in time: later writes, from any connection, stay unseen.

        The view runs on a dedicated read-only connection inside a deferred transaction, so it
        never takes the write lock and never delays a writer; the connection is closed on exit.
        ``:memory:`` has one connection only, so there the view is the live cache.
        """
        async with self._db.read_snapshot() as frozen:
            if frozen is self._db:
                yield self
                return
            view = copy.copy(self)
            view._db = frozen
            yield view


__all__ = ["SnapshotMixin"]
