"""A sync that fails in an unexpected way shows the source as failing instead of healthy."""

from __future__ import annotations

from datetime import UTC, datetime

from notesmcp.core.errors import AdapterError
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState
from tests.aggregator.test_background_sync import _make_service


class _Source(BaseSource):
    is_remote = True
    identity = ""

    def __init__(self, name: str, *, explode: bool, error: Exception | None = None) -> None:
        self.name = name
        self._explode = explode
        self._error = error
        self._last_sync_at: datetime | None = None
        self._last_error = None

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        if self._error is not None:
            raise self._error
        if self._explode:
            raise KeyError("id")  # not one of the errors a sync is expected to raise
        self._last_sync_at = datetime.now(UTC)
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=self._last_sync_at,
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
    status = source.sync_state()
    assert status.last_error is not None and "KeyError" in status.last_error
    await cache.close()


async def test_a_good_sync_leaves_no_error(tmp_path) -> None:  # type: ignore[no-untyped-def]
    source = _Source("notion", explode=False)
    svc, cache = await _make_service(tmp_path, {"notion": source})
    result = await svc.sync_source("notion")
    assert result.outcome == "ok"
    assert source.sync_state().last_error is None
    await cache.close()


async def test_a_foreign_errors_text_never_reaches_the_card(tmp_path) -> None:  # type: ignore[no-untyped-def]
    leaky = RuntimeError("GET https://api.example.com/x?sig=SECRET failed reading C:/Users/USER/key")
    source = _Source("github", explode=True, error=leaky)
    svc, cache = await _make_service(tmp_path, {"github": source})
    assert (await svc.sync_source("github")).outcome == "failed"
    assert source.sync_state().last_error == "sync failed: RuntimeError"
    await cache.close()


async def test_our_own_errors_keep_their_words(tmp_path) -> None:  # type: ignore[no-untyped-def]
    source = _Source(
        "github",
        explode=True,
        error=AdapterError(backend="github", message="the token was rejected (401)"),
    )
    svc, cache = await _make_service(tmp_path, {"github": source})
    assert (await svc.sync_source("github")).outcome == "failed"
    assert "token was rejected" in (source.sync_state().last_error or "")
    await cache.close()
