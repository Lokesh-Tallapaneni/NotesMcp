"""Service-layer tests for bulk_snooze / bulk_archive / bulk_tag.

Mirrors the in-memory fixture style of test_agent_context.py.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ItemQuery
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState
from tests.databases import make_cache


class _NoopSource(BaseSource):
    identity = ""

    def __init__(self, name: str, *, is_remote: bool = True) -> None:
        self.name = name
        self.is_remote = is_remote
        self.gate = asyncio.Event()
        self.gate.set()

    async def sync(self, *, since, identity):
        await self.gate.wait()
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=None,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


@pytest.fixture
async def svc(tmp_path) -> AggregatorService:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    s = AggregatorService(
        cache=cache,
        sources={
            "local": _NoopSource("local", is_remote=False),
            "github": _NoopSource("github"),
        },
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    yield s
    await cache.close()


async def _seed_item(
    svc: AggregatorService,
    *,
    item_id: str,
    source: str,
    is_task: bool = True,
    done: bool = False,
) -> None:
    await svc._cache.upsert_item(
        id=item_id,
        source=source,
        external_id=None if source == "local" else item_id,
        title=f"{source}-{item_id}",
        body="",
        is_task=is_task,
        done=done,
    )


@pytest.mark.asyncio
async def test_bulk_snooze_skips_remote_items(svc) -> None:
    for i in range(10):
        await _seed_item(svc, item_id=f"L{i}", source="local")
    for i in range(5):
        await _seed_item(svc, item_id=f"G{i}", source="github")

    until = datetime.now(UTC) + timedelta(days=1)
    result = await svc.bulk_snooze(query=ItemQuery(is_task=True, done=False), until=until)

    assert result.matched == 15
    assert result.applied == 10
    assert result.skipped == 5
    refused = [r for r in result.results if not r.ok]
    assert len(refused) == 5
    assert all(r.error == "read_only" for r in refused)
    assert all(r.source == "github" for r in refused)
    assert all(r.previous == {"snoozed_until": None} for r in result.results if r.ok)


@pytest.mark.asyncio
async def test_bulk_snooze_until_propagates(svc) -> None:
    await _seed_item(svc, item_id="L1", source="local")
    until = datetime.now(UTC) + timedelta(hours=6)
    await svc.bulk_snooze(query=ItemQuery(is_task=True, done=False), until=until)

    row = await svc._cache.get_item_row("L1")
    assert row is not None
    assert row["snoozed_until"] is not None
    assert datetime.fromisoformat(str(row["snoozed_until"])) == until


@pytest.mark.asyncio
async def test_bulk_archive_empty_match_is_noop(svc) -> None:
    result = await svc.bulk_archive(query=ItemQuery(is_task=True, done=False))
    assert result.matched == 0
    assert result.applied == 0
    assert result.skipped == 0
    assert all(r.ok for r in result.results)


@pytest.mark.asyncio
async def test_bulk_archive_archives_matched_local_items(svc) -> None:
    await _seed_item(svc, item_id="L1", source="local")
    await _seed_item(svc, item_id="L2", source="local")

    result = await svc.bulk_archive(query=ItemQuery(is_task=True, done=False))
    assert result.applied == 2

    row = await svc._cache.get_item_row("L1")
    assert row is not None
    assert bool(row["archived"]) is True


@pytest.mark.asyncio
async def test_bulk_tag_requires_add_or_remove(svc) -> None:
    with pytest.raises(ValidationError):
        await svc.bulk_tag(query=ItemQuery(), add=(), remove=())


@pytest.mark.asyncio
async def test_bulk_tag_add_creates_missing_tags(svc) -> None:
    await _seed_item(svc, item_id="L1", source="local")

    result = await svc.bulk_tag(query=ItemQuery(is_task=True, done=False), add=("brand-new-tag",))
    assert result.applied == 1

    tag_row = await svc._cache.get_tag_by_name("brand-new-tag")
    assert tag_row is not None


@pytest.mark.asyncio
async def test_bulk_tag_remove_skips_nonexistent_tag(svc) -> None:
    await _seed_item(svc, item_id="L1", source="local")
    # Removing a tag the item doesn't have is a per-item no-op, not a skip.
    result = await svc.bulk_tag(
        query=ItemQuery(is_task=True, done=False), remove=("never-applied",)
    )
    assert result.matched == 1
    assert result.applied == 1
    assert result.skipped == 0


@pytest.mark.asyncio
async def test_bulk_op_exceeding_max_limit_raises(svc) -> None:
    for i in range(1001):
        await _seed_item(svc, item_id=f"L{i:04d}", source="local")

    until = datetime.now(UTC) + timedelta(days=1)
    with pytest.raises(ValidationError):
        await svc.bulk_snooze(query=ItemQuery(is_task=True, done=False, limit=2000), until=until)


@pytest.mark.asyncio
async def test_bulk_snooze_respects_source_filter(svc) -> None:
    for i in range(3):
        await _seed_item(svc, item_id=f"L{i}", source="local")
    for i in range(3):
        await _seed_item(svc, item_id=f"G{i}", source="github")

    until = datetime.now(UTC) + timedelta(days=1)
    result = await svc.bulk_snooze(
        query=ItemQuery(is_task=True, done=False), until=until, source="local"
    )

    assert result.matched == 3
    assert result.applied == 3
    assert result.skipped == 0
    assert all(r.ok for r in result.results)


@pytest.mark.asyncio
async def test_bulk_archive_does_not_silently_truncate_at_default_limit(
    svc, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bulk op with the default `ItemQuery.limit=100` must not silently truncate.

    Regression for Bug 4 — `_run_bulk` previously honored the caller's limit
    and reported `matched=100, applied=100` even when 800 rows matched.
    """
    # A slow machine needs longer than the time limit for this many; only the row limit is tested.
    monkeypatch.setattr("notesmcp.aggregator.bulk.BULK_TIME_BUDGET", timedelta(minutes=5))
    for i in range(800):
        await _seed_item(svc, item_id=f"L{i:04d}", source="local")

    result = await svc.bulk_archive(query=ItemQuery(is_task=True, done=False))
    assert result.matched == 800
    assert result.applied == 800
    assert result.skipped == 0


@pytest.mark.asyncio
async def test_every_item_gets_a_result(svc) -> None:
    for i in range(60):
        await _seed_item(svc, item_id=f"G{i:02d}", source="github")

    until = datetime.now(UTC) + timedelta(days=1)
    result = await svc.bulk_snooze(query=ItemQuery(is_task=True, done=False), until=until)

    assert result.matched == 60
    assert result.applied == 0
    assert result.skipped == 60
    assert len(result.results) == 60 and not any(r.ok for r in result.results)


async def test_a_provider_failure_skips_that_item_and_the_batch_goes_on(svc) -> None:
    from notesmcp.core.errors import AdapterError, RateLimitFloorReached

    for item_id in ("L1", "L2", "L3"):
        await _seed_item(svc, item_id=item_id, source="local")
    for item_id in ("G1", "G2"):
        await _seed_item(svc, item_id=item_id, source="github")
    tried: list[str] = []

    async def mark_done(item_id, *, force=False) -> None:
        tried.append(str(item_id))
        if item_id == "L2":
            raise AdapterError(backend="local", message="disk full")
        if str(item_id).startswith("G"):
            raise RateLimitFloorReached(source="github", remaining=3, floor=10)

    svc._writes.mark_done = mark_done
    result = await svc.bulk_complete(query=ItemQuery(is_task=True))
    reasons = {r.item_id: r.error for r in result.results if not r.ok}
    assert {r.item_id for r in result.results if r.ok} == {"L1", "L3"}
    assert reasons == {
        "L2": "adapter_error",
        "G1": "ratelimit_floor",
        "G2": "ratelimit_floor",
    }
    # The rest of a source past its rate-limit floor is not tried.
    assert len([t for t in tried if t.startswith("G")]) == 1
    assert result.applied + result.skipped == result.matched == 5


async def test_a_bulk_run_past_its_time_budget_skips_the_rest(svc: AggregatorService) -> None:
    from notesmcp.aggregator.bulk import BULK_TIME_BUDGET, TIME_BUDGET_REASON

    ids = [str((await svc.add_item(title=f"Task {n}", is_task=True)).id) for n in range(4)]
    start = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
    ticks = iter(range(100))

    def slow_clock() -> datetime:  # every reading is a third of the budget later
        return start + next(ticks) * (BULK_TIME_BUDGET / 3)

    svc._bulk._clock = slow_clock
    result = await svc.bulk_complete(query=ItemQuery(is_task=True))
    assert result.matched == 4 and result.applied + result.skipped == 4
    assert 0 < result.applied < 4
    assert {r.error for r in result.results if not r.ok} == {TIME_BUDGET_REASON}
    done = {i for i in ids if (await svc.cache.get_item_row(i) or {}).get("done")}
    assert done == {r.item_id for r in result.results if r.ok}
