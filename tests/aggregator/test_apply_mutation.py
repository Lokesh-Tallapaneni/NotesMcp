"""Direct tests for AggregatorService._apply_mutation.

End-to-end mutation coverage lives in tests/aggregator/test_remote_writes.py.
This module pins the invariants of the shared helper itself:

- per-source lock is acquired exactly once per mutation
- on remote success, the cache row is rewritten with field_updates merged in
- on remote failure, the cache row is NOT touched
"""

from __future__ import annotations

import asyncio

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SourceStatus, SyncResult


class _NoopLocal(BaseSource):
    name = "local"
    is_remote = False

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    async def sync_status(self) -> SourceStatus:
        return SourceStatus(
            name=self.name,
            last_sync_at=None,
            items_cached=0,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


class _TrackingRemote(_NoopLocal):
    """Remote source that records every set_body call and can fail on demand."""

    is_remote = True

    def __init__(self, name: str, *, fail: bool = False) -> None:
        self.name = name
        self._fail = fail
        self.calls: list[dict[str, object]] = []

    async def set_body(self, *, external_id, external_url, body) -> None:  # type: ignore[no-untyped-def]
        self.calls.append({"external_id": external_id, "body": body})
        if self._fail:
            raise ValidationError(field="body", reason="remote rejected")


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _svc(cache: UnifiedCache, sources: dict[str, object]) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources=sources,  # type: ignore[arg-type]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


@pytest.mark.asyncio
async def test_apply_mutation_acquires_per_source_lock_exactly_once(
    cache: UnifiedCache,
) -> None:
    """The per-source lock guards exactly one remote-write + cache-write pair."""
    gh = _TrackingRemote("github")
    svc = _svc(cache, {"local": _NoopLocal(), "github": gh})
    await cache.upsert_item(
        id="R1",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="orig",
        is_task=True,
        done=False,
    )

    lock = svc._locks["github"]
    acquire_count = 0
    real_acquire = lock.acquire

    async def counting_acquire() -> bool:
        nonlocal acquire_count
        acquire_count += 1
        return await real_acquire()

    lock.acquire = counting_acquire  # type: ignore[method-assign]
    try:
        await svc._writes._apply_mutation(
            ItemId("R1"),
            op="set_body",
            field_updates={"body": "new", "updated_at": "2026-06-19T00:00:00+00:00"},
            remote_kwargs={"body": "new"},
        )
    finally:
        lock.acquire = real_acquire  # type: ignore[method-assign]

    assert acquire_count == 1
    assert not lock.locked()
    assert gh.calls == [{"external_id": "42", "body": "new"}]


@pytest.mark.asyncio
async def test_apply_mutation_writes_cache_after_remote_success(
    cache: UnifiedCache,
) -> None:
    """field_updates are merged into the cache row once the remote write succeeds."""
    gh = _TrackingRemote("github")
    svc = _svc(cache, {"local": _NoopLocal(), "github": gh})
    await cache.upsert_item(
        id="R2",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="orig",
        is_task=True,
        done=False,
    )

    await svc._writes._apply_mutation(
        ItemId("R2"),
        op="set_body",
        field_updates={"body": "updated", "updated_at": "2026-06-19T00:00:00+00:00"},
        remote_kwargs={"body": "updated"},
    )

    row = await cache.get_item_row("R2")
    assert row is not None
    assert row["body"] == "updated"
    assert row["source"] == "github"
    assert row["external_id"] == "42"


@pytest.mark.asyncio
async def test_apply_mutation_skips_cache_write_when_remote_fails(
    cache: UnifiedCache,
) -> None:
    """A ValidationError from _remote_write must abort before the cache row is touched."""
    gh = _TrackingRemote("github", fail=True)
    svc = _svc(cache, {"local": _NoopLocal(), "github": gh})
    await cache.upsert_item(
        id="R3",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="orig",
        is_task=True,
        done=False,
    )

    with pytest.raises(ValidationError):
        await svc._writes._apply_mutation(
            ItemId("R3"),
            op="set_body",
            field_updates={"body": "ignored", "updated_at": "2026-06-19T00:00:00+00:00"},
            remote_kwargs={"body": "ignored"},
        )

    row = await cache.get_item_row("R3")
    assert row is not None
    assert row["body"] == "orig"
    assert not svc._locks["github"].locked()


_ = asyncio  # keep import for pytest-asyncio plugin
