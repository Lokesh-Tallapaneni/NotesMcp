"""The record queries as their own repository, reached as ``cache.records``."""

from __future__ import annotations

from typing import TYPE_CHECKING

from notesmcp.cache._host import CacheRepository
from notesmcp.cache._record_events import RecordEventsMixin
from notesmcp.cache._record_history import RecordHistoryMixin
from notesmcp.cache._record_links import RecordLinksMixin
from notesmcp.cache._record_search import RecordSearchMixin
from notesmcp.cache._records import RecordsMixin

if TYPE_CHECKING:
    from notesmcp.core.fence import Fence
    from notesmcp.storage.contract import Database


class RecordStore(
    RecordsMixin,
    RecordLinksMixin,
    RecordHistoryMixin,
    RecordEventsMixin,
    RecordSearchMixin,
    CacheRepository,
):
    """Every record query, kept to the projects of the cache it was reached from."""

    def __init__(self, *, database: Database, fence: Fence | None = None) -> None:
        super().__init__(database=database)
        self._fence = fence


__all__ = ["RecordStore"]
