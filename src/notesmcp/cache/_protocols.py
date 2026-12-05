"""What the cache mixins expect from the class that combines them (``UnifiedCache``)."""

from __future__ import annotations

from contextlib import _AsyncGeneratorContextManager
from typing import TYPE_CHECKING, Protocol

import aiosqlite

if TYPE_CHECKING:
    from notesmcp.adapters._sqlite_cache import TransactionBlock


class CacheHost(Protocol):
    """Connection and transaction members provided by ``SqliteCacheBase``."""

    def _require_conn(self) -> aiosqlite.Connection: ...

    def _current_transaction(self) -> TransactionBlock | None: ...

    def transaction(
        self, *, commit: bool = True
    ) -> _AsyncGeneratorContextManager[aiosqlite.Connection]: ...
