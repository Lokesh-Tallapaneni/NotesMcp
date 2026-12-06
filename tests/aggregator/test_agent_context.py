"""Unit tests for AggregatorService.agent_context().

Mirrors the test style of test_service.py: in-memory UnifiedCache + a
small _NoopSource test double + direct cache upserts to seed state.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.provider import HealthCheck, SourceStatus, SyncResult
from notesmcp.aggregator.service import AggregatorService
from notesmcp.aggregator.views import AGENT_CONTEXT_PRIMARY_CAP
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.base import BaseSource


class _NoopSource(BaseSource):
    """Test double matching the SourceProvider Protocol."""

    identity = ""

    def __init__(self, name: str, *, is_remote: bool = True) -> None:
        self.name = name
        self.is_remote = is_remote
        self.sync_calls = 0
        self.gate = asyncio.Event()
        self.gate.set()

    async def sync(self, *, since, identity):
        self.sync_calls += 1
        await self.gate.wait()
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


def _stub(name: str) -> UnconfiguredSource:
    schema = CredentialSchema(source=name, title=name, fields=())
    return UnconfiguredSource(name=name, schema=schema)


@pytest.fixture
async def svc(tmp_path) -> AggregatorService:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    s = AggregatorService(
        cache=cache,
        sources={"local": _NoopSource("local", is_remote=False), "github": _NoopSource("github")},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    yield s
    await cache.close()


@pytest.mark.asyncio
async def test_empty_state_returns_empty_lists(svc) -> None:
    ctx = await svc.agent_context()
    assert ctx.overdue == ()
    assert ctx.due_today == ()
    assert ctx.inbox == ()
    assert ctx.assigned_to_me == ()
    assert ctx.stale == ()
    assert ctx.recently_done == ()
    assert ctx.snoozed_waking_today == ()
    assert len(ctx.sources) == 2
    assert ctx.counts.overdue == 0
    assert ctx.counts.due_today == 0
    assert ctx.counts.inbox == 0
    assert ctx.counts.assigned_to_me == 0
    assert ctx.counts.stale == 0


@pytest.mark.asyncio
async def test_overdue_takes_priority_over_due_today(svc) -> None:
    """An overdue item must not be redundantly listed in due_today."""
    yesterday = datetime.now(UTC) - timedelta(days=1)
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="overdue-task",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        due_at=yesterday,
    )
    ctx = await svc.agent_context()
    overdue_ids = {i.id for i in ctx.overdue}
    due_today_ids = {i.id for i in ctx.due_today}
    assert "L1" in overdue_ids
    assert "L1" not in due_today_ids


@pytest.mark.asyncio
async def test_assigned_to_me_dedup_against_overdue(svc) -> None:
    """An overdue assigned-to-me item appears only under overdue."""
    yesterday = datetime.now(UTC) - timedelta(days=1)
    await svc._cache.upsert_item(
        id="G1",
        source="github",
        external_id="1",
        title="overdue-and-assigned",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=True,
        due_at=yesterday,
    )
    ctx = await svc.agent_context()
    overdue_ids = {i.id for i in ctx.overdue}
    assigned_ids = {i.id for i in ctx.assigned_to_me}
    assert "G1" in overdue_ids
    assert "G1" not in assigned_ids


@pytest.mark.asyncio
async def test_caps_respected(svc) -> None:
    """Seed more than the primary cap of overdue items, assert exactly cap returned."""
    yesterday = datetime.now(UTC) - timedelta(days=1)
    count = AGENT_CONTEXT_PRIMARY_CAP + 25
    for i in range(count):
        await svc._cache.upsert_item(
            id=f"L{i:03d}",
            source="local",
            external_id=None,
            title=f"overdue-{i}",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
            due_at=yesterday,
        )
    ctx = await svc.agent_context()
    assert len(ctx.overdue) == AGENT_CONTEXT_PRIMARY_CAP


@pytest.mark.asyncio
async def test_counts_are_full_bucket_sizes(svc) -> None:
    yesterday = datetime.now(UTC) - timedelta(days=1)
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    await svc._cache.upsert_item(
        id="O1",
        source="local",
        external_id=None,
        title="overdue",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        due_at=yesterday,
    )
    await svc._cache.upsert_item(
        id="D1",
        source="local",
        external_id=None,
        title="due-today",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        due_at=start + timedelta(hours=8),
    )
    await svc._cache.upsert_item(
        id="I1",
        source="local",
        external_id=None,
        title="inbox-loose",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    ctx = await svc.agent_context()
    assert ctx.counts.overdue == len(ctx.overdue) == 1
    assert ctx.counts.due_today == len(ctx.due_today) == 1
    # Counts are full bucket sizes: the overdue and due-today tasks are in the inbox too,
    # though the de-duplicated inbox list shows only the loose note.
    assert ctx.counts.inbox == 3 and [i.title for i in ctx.inbox] == ["inbox-loose"]
    assert ctx.counts.assigned_to_me == len(ctx.assigned_to_me)
    assert ctx.counts.stale == len(ctx.stale)


@pytest.mark.asyncio
async def test_source_health_summary(tmp_path) -> None:
    """1 configured + 7 unconfigured stubs → 1 healthy (grey/green) + 7 amber."""
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        sources: dict[str, object] = {"local": _NoopSource("local", is_remote=False)}
        for name in ("github", "notion", "azure", "todoist", "dropbox", "s3", "gdrive"):
            sources[name] = _stub(name)
        svc = AggregatorService(
            cache=cache,
            sources=sources,  # type: ignore[arg-type]
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        ctx = await svc.agent_context()
        assert ctx.counts.sources_amber == 7
        # local is configured but unsynced → grey, not amber/green/red.
        assert ctx.counts.sources_red == 0
        assert ctx.counts.sources_healthy == 0
        assert ctx.counts.sources_grey == 1
        # Invariant: every source falls into exactly one bucket.
        assert (
            ctx.counts.sources_healthy
            + ctx.counts.sources_amber
            + ctx.counts.sources_red
            + ctx.counts.sources_grey
            == len(ctx.sources)
        )
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_overdue_cap_keeps_oldest_due(svc) -> None:
    """Under cap pressure, the OLDEST-due overdue items survive — not the most-recently-updated."""
    base = datetime.now(UTC) - timedelta(days=1)
    count = 60
    for i in range(count):
        # i=0 is most-overdue (oldest due_at); i=59 is least-overdue.
        await svc._cache.upsert_item(
            id=f"O{i:03d}",
            source="local",
            external_id=None,
            title=f"overdue-{i}",
            body="",
            is_task=True,
            done=False,
            assigned_to_me=False,
            due_at=base - timedelta(hours=count - i),
        )
    ctx = await svc.agent_context()
    assert len(ctx.overdue) == AGENT_CONTEXT_PRIMARY_CAP
    returned_ids = {it.id for it in ctx.overdue}
    expected_oldest_ids = {f"O{i:03d}" for i in range(AGENT_CONTEXT_PRIMARY_CAP)}
    assert returned_ids == expected_oldest_ids


@pytest.mark.asyncio
async def test_agent_context_partial_on_subcall_failure(svc, monkeypatch) -> None:
    """A single sub-call failure must not cascade — briefing returns with partial=True."""

    async def boom(*, source=None, limit=None):
        raise RuntimeError("torn cache")

    # agent_context() lives on the views collaborator and calls
    # self.find_assigned_to_me — patching svc.find_assigned_to_me (a thin
    # proxy) does not intercept the internal call after F9.
    monkeypatch.setattr(svc._views, "find_assigned_to_me", boom)
    ctx = await svc.agent_context()
    assert ctx.partial is True
    assert ctx.assigned_to_me == ()
    # Other buckets still resolved.
    assert len(ctx.sources) == 2


@pytest.mark.asyncio
async def test_inbox_takes_priority_over_stale(svc) -> None:
    """Item qualifying for both inbox (no project) and stale (>14d old) lands in inbox only."""
    long_ago = datetime.now(UTC) - timedelta(days=30)
    await svc._cache.upsert_item(
        id="IS1",
        source="local",
        external_id=None,
        title="loose-and-stale",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        project_id=None,
        created_at=long_ago,
        updated_at=long_ago,
    )
    ctx = await svc.agent_context()
    inbox_ids = {i.id for i in ctx.inbox}
    stale_ids = {i.id for i in ctx.stale}
    assert "IS1" in inbox_ids
    assert "IS1" not in stale_ids
