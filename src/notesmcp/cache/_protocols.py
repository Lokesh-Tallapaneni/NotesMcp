"""What the cache mixins expect from the class that combines them (``UnifiedCache``)."""

from __future__ import annotations

import functools
import sqlite3
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import _AsyncGeneratorContextManager
from typing import TYPE_CHECKING, Any, Concatenate, ParamSpec, Protocol, TypeVar

import aiosqlite

from notesmcp.adapters._sqlite_cache import RUNS_IN_TRANSACTION

if TYPE_CHECKING:
    from notesmcp.adapters._sqlite_cache import TransactionBlock
    from notesmcp.core.fence import Fence


_T = TypeVar("_T")


class CacheHost(Protocol):
    """Connection and transaction members provided by ``SqliteCacheBase``."""

    # The fence of a copy from ``UnifiedCache.fenced``; None on the cache itself.
    _fence: Fence | None

    def _require_conn(self) -> aiosqlite.Connection: ...

    def _current_transaction(self) -> TransactionBlock | None: ...

    async def batch(self, fn: Callable[[sqlite3.Connection], _T]) -> _T: ...

    def transaction(
        self, *, commit: bool = True
    ) -> _AsyncGeneratorContextManager[aiosqlite.Connection]: ...


_Host = TypeVar("_Host", bound=CacheHost)
_P = ParamSpec("_P")
_R = TypeVar("_R")


def writes(
    method: Callable[Concatenate[_Host, _P], Awaitable[_R]],
) -> Callable[Concatenate[_Host, _P], Coroutine[Any, Any, _R]]:
    """Run a writing method inside ``transaction()``: on the writer, under the write lock.

    Outside a block, a write on the shared read connection waits out SQLite's busy timeout
    there while another task holds the write lock, and every read in the app queues behind it.
    Inside a caller's block this is a savepoint of that block.
    """

    @functools.wraps(method)
    async def run(self: _Host, /, *args: _P.args, **kwargs: _P.kwargs) -> _R:
        async with self.transaction():
            return await method(self, *args, **kwargs)

    setattr(run, RUNS_IN_TRANSACTION, True)
    return run


__all__ = ["CacheHost", "writes"]
