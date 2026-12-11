"""What the cache mixins expect from the class that combines them (``UnifiedCache``)."""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import AbstractAsyncContextManager
from typing import TYPE_CHECKING, Any, Concatenate, ParamSpec, Protocol, TypeVar

from notesmcp.cache._host import RUNS_IN_TRANSACTION

if TYPE_CHECKING:
    from notesmcp.core.fence import Fence
    from notesmcp.storage.contract import Database


class CacheHost(Protocol):
    """The database and blocks provided by ``CacheBase``."""

    _db: Database
    # The fence of a copy from ``UnifiedCache.fenced``; None on the cache itself.
    _fence: Fence | None

    def transaction(self, *, commit: bool = True) -> AbstractAsyncContextManager[Database]: ...

    async def defer_until_commit(
        self, callback: Callable[[], Awaitable[object] | object]
    ) -> None: ...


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
