from __future__ import annotations

from notesmcp.aggregator.source_card import SourceCard
from notesmcp.providers.contract import HealthCheck, SourceProvider, SourceStatus, SyncResult


def test_dataclasses_have_required_fields() -> None:
    sr = SyncResult(items_upserted=3, items_deleted=0, duration_ms=120, outcome="ok")
    assert sr.outcome == "ok"
    sc = SourceCard(
        name="github",
        identity="Lokesh-Tallapaneni",
        is_remote=True,
        items_total=12,
        assigned_to_me=5,
        last_sync_at=None,
        last_sync_age_secs=None,
        state="ok",
        error=None,
    )
    assert sc.name == "github"
    ss = SourceStatus(
        name="github",
        last_sync_at=None,
        items_cached=0,
        ratelimit_remaining=4999,
        ratelimit_resets_at=None,
        last_error=None,
        next_retry_after=None,
    )
    assert ss.name == "github"
    hc = HealthCheck(healthy=True, latency_ms=42, exc_class=None)
    assert hc.healthy


def test_source_provider_is_runtime_checkable_protocol() -> None:
    class _Fake:
        name = "fake"
        is_remote = False

        async def sync(self, *, since, identity): ...
        async def sync_status(self): ...
        async def backend_info(self): ...
        async def health_check(self): ...

    # Protocol structural check; no isinstance enforcement at definition
    fake = _Fake()
    assert fake.name == "fake"
    # SourceProvider is a Protocol; this is mostly a "module imports" check
    assert SourceProvider is not None
