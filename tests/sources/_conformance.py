"""Contract every remote SourceProvider must satisfy when it syncs into UnifiedCache.

Ported from the legacy ``tests/adapters/_conformance.py`` (StorageAdapter contract): the parts
that still describe the running path (sync idempotence, status, health, failure isolation).
Subclass ``SourceConformance`` in a per-system module and implement the hooks.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractContextManager, asynccontextmanager
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.providers.contract import searchable
from tests.databases import make_cache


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
        c = make_cache(str(tmp_path / "u.db"))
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

    async def test_sync_state_reports_the_finished_sync(self, cache: UnifiedCache) -> None:
        source = self.make_source(cache)
        with self.upstream():
            await self._sync(source)
        status = source.sync_state()
        assert status.name == self.source_name
        assert status.last_sync_at is not None
        assert status.last_error is None

    async def test_one_upstream_page_is_stored_in_one_transaction(
        self, cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = self.make_source(cache)
        store_type = type(source._store)
        real = store_type.transaction
        opened: list[None] = []

        @asynccontextmanager
        async def counted(store: Any) -> AsyncIterator[None]:
            opened.append(None)
            async with real(store):
                yield

        monkeypatch.setattr(store_type, "transaction", counted)
        with self.upstream():
            await self._sync(source)
        assert len(self.expected_external_ids) > 1
        assert len(opened) == 1, f"{len(opened)} transactions for one page"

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
        assert source.sync_state().last_error is not None

    @pytest.mark.parametrize("bad", ["../projects/1", "1/../../me", "1?x=1", "a b", ""])
    async def test_import_remote_refuses_an_id_that_is_not_one(
        self, cache: UnifiedCache, bad: str
    ) -> None:
        """The id lands in an API path: a provider checks its shape before any request, so a
        caller cannot point it at another endpoint with the owner's token (S7-02)."""
        source = self.make_source(cache)
        if not searchable(source, self.source_name):
            pytest.skip(f"{self.source_name} has no remote search to import from")
        with self.upstream(), pytest.raises(ValidationError) as caught:
            await source.import_remote(bad)
        assert caught.value.field == "external_id"

    async def test_source_is_remote(self, cache: UnifiedCache) -> None:
        source = self.make_source(cache)
        assert source.is_remote is True
        assert source.name == self.source_name


__all__ = ["SourceConformance"]
