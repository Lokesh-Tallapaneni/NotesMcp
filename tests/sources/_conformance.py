"""Contract every remote SourceProvider must satisfy when it syncs into UnifiedCache.

Ported from the legacy ``tests/adapters/_conformance.py`` (StorageAdapter contract): the parts
that still describe the running path (sync idempotence, status, health, failure isolation).
Subclass ``SourceConformance`` in a per-system module and implement the hooks.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractContextManager
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache


class SourceConformance:
    """Hooks: ``make_source``, ``upstream``, ``failing_upstream``, ``expected_external_ids``."""

    source_name: str
    identity: str | None = None

    def make_source(self, cache: UnifiedCache) -> Any:
        """Build the source under test, configured to talk to the fake upstream."""
        raise NotImplementedError

    def upstream(self) -> AbstractContextManager[Any]:
        """Fake upstream that answers a full sync with the items in ``expected_external_ids``."""
        raise NotImplementedError

    def failing_upstream(self) -> AbstractContextManager[Any]:
        """Fake upstream whose item listing fails with a server error."""
        raise NotImplementedError

    expected_external_ids: frozenset[str]

    @pytest.fixture
    async def cache(self, tmp_path: Any) -> AsyncIterator[UnifiedCache]:
        c = UnifiedCache(path=str(tmp_path / "u.db"))
        await c.open()
        await c.migrate()
        yield c
        await c.close()

    async def _sync(self, source: Any) -> Any:
        return await source.sync(since=None, identity=self.identity)

    async def _external_ids(self, cache: UnifiedCache) -> list[str]:
        rows = await cache.find_item_rows(source=self.source_name, include_archived=True)
        return sorted(str(r["external_id"]) for r in rows)

    async def test_sync_writes_every_upstream_item(self, cache: UnifiedCache) -> None:
        source = self.make_source(cache)
        with self.upstream():
            result = await self._sync(source)
        assert result.outcome == "ok"
        assert await self._external_ids(cache) == sorted(self.expected_external_ids)

    async def test_sync_is_idempotent(self, cache: UnifiedCache) -> None:
        source = self.make_source(cache)
        with self.upstream():
            await self._sync(source)
            first = await cache.find_item_rows(source=self.source_name, include_archived=True)
            result = await self._sync(source)
        second = await cache.find_item_rows(source=self.source_name, include_archived=True)
        assert result.outcome == "ok"
        assert sorted(str(r["id"]) for r in first) == sorted(str(r["id"]) for r in second)

    async def test_sync_status_counts_cached_items(self, cache: UnifiedCache) -> None:
        source = self.make_source(cache)
        with self.upstream():
            await self._sync(source)
        status = await source.sync_status()
        assert status.name == self.source_name
        assert status.items_cached == len(self.expected_external_ids)
        assert status.last_sync_at is not None
        assert status.last_error is None

    async def test_failed_sync_keeps_the_cache_and_reports_the_error(
        self, cache: UnifiedCache
    ) -> None:
        source = self.make_source(cache)
        with self.upstream():
            await self._sync(source)
        with self.failing_upstream():
            result = await self._sync(source)
        assert result.outcome == "failed"
        assert await self._external_ids(cache) == sorted(self.expected_external_ids)
        assert (await source.sync_status()).last_error is not None

    async def test_source_is_remote(self, cache: UnifiedCache) -> None:
        source = self.make_source(cache)
        assert source.is_remote is True
        assert source.name == self.source_name


__all__ = ["SourceConformance"]
