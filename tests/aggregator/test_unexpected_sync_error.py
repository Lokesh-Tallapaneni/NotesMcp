"""A sync that fails in an unexpected way shows the source as failing instead of healthy."""

from __future__ import annotations

from datetime import UTC, datetime

from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult
from notesmcp.sources.base import BaseSource
from tests.aggregator.test_background_sync import _make_service


class _Source(BaseSource):
    is_remote = True
    identity = ""

    def __init__(self, name: str, *, explode: bool) -> None:
        self.name = name
        self._explode = explode
        self._last_sync_at: datetime | None = None
        self._last_error = None

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        if self._explode:
            raise KeyError("id")  # not one of the errors a sync is expected to raise
        self._last_sync_at = datetime.now(UTC)
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=self._last_sync_at,
            items_cached=0,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=self._last_error,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


async def test_an_unexpected_error_is_remembered_on_the_source(tmp_path) -> None:  # type: ignore[no-untyped-def]
    source = _Source("github", explode=True)
    svc, cache = await _make_service(tmp_path, {"github": source})
    result = await svc.sync_source("github")
    assert result.outcome == "failed"
    status = await source.sync_status()
    assert status.last_error is not None and "KeyError" in status.last_error
    await cache.close()


async def test_a_good_sync_leaves_no_error(tmp_path) -> None:  # type: ignore[no-untyped-def]
    source = _Source("notion", explode=False)
    svc, cache = await _make_service(tmp_path, {"notion": source})
    result = await svc.sync_source("notion")
    assert result.outcome == "ok"
    assert (await source.sync_status()).last_error is None
    await cache.close()


async def test_a_source_that_cannot_record_errors_still_reports_the_failure(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class Plain(_Source):
        note_sync_failure = None  # type: ignore[assignment]

    svc, cache = await _make_service(tmp_path, {"todoist": Plain("todoist", explode=True)})
    assert (await svc.sync_source("todoist")).outcome == "failed"
    await cache.close()
