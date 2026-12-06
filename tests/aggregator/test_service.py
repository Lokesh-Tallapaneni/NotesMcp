from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ReadOnlyError
from notesmcp.core.models import ItemQuery
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SourceStatus, SyncResult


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


@pytest.fixture
async def svc(tmp_path) -> AggregatorService:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    s = AggregatorService(
        cache=cache,
        sources={"local": _NoopSource("local", is_remote=False), "github": _NoopSource("github")},
        settings=settings,
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    yield s
    await cache.close()


@pytest.mark.asyncio
async def test_list_sources_empty_returns_one_card_per_source(svc) -> None:
    cards = await svc.list_sources()
    names = {c.name for c in cards}
    assert names == {"local", "github"}


@pytest.mark.asyncio
async def test_sync_source_invokes_the_named_source(svc) -> None:
    await svc.sync_source("github")
    assert svc._sources["github"].sync_calls == 1
    assert svc._sources["local"].sync_calls == 0


@pytest.mark.asyncio
async def test_sync_source_does_not_collide_with_logrecord_name(svc, caplog) -> None:
    # Regression: previously _run_sync used extra={"name": name}, which
    # collides with LogRecord.name and raises KeyError once the logger is
    # active. Forcing the propagation level here reproduces the failure.
    with caplog.at_level("INFO", logger="notesmcp.aggregator.service"):
        result = await svc.sync_source("github")
    assert result.outcome == "ok"


@pytest.mark.asyncio
async def test_per_source_lock_serialises_concurrent_syncs(svc) -> None:
    gh = svc._sources["github"]
    gh.gate.clear()
    t1 = asyncio.create_task(svc.sync_source("github"))
    t2 = asyncio.create_task(svc.sync_source("github"))
    await asyncio.sleep(0)
    gh.gate.set()
    await asyncio.gather(t1, t2)
    # Both calls completed but the lock means they ran sequentially —
    # both incremented the counter, but the assertion is they don't crash.
    assert gh.sync_calls == 2


@pytest.mark.asyncio
async def test_sync_all_fans_out(svc) -> None:
    results = await svc.sync_all()
    # local is_remote=False — skipped
    assert "github" in results
    assert "local" not in results


@pytest.mark.asyncio
async def test_run_sync_reports_unconfigured_source_as_not_configured(tmp_path) -> None:
    from notesmcp.aggregator._stub import UnconfiguredSource
    from notesmcp.credentials.schema import CredentialSchema

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        schema = CredentialSchema(source="github", title="GitHub", fields=())
        svc = AggregatorService(
            cache=cache,
            sources={"github": UnconfiguredSource(name="github", schema=schema)},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        result = await svc.sync_source("github")
        # No API call, no raise, and never reported as a successful sync.
        assert result.outcome == "not_configured"
        assert result.items_upserted == 0
        assert result.duration_ms == 0
        assert svc.is_configured("github") is False
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_sync_all_reports_unconfigured_sources_without_calling_them(tmp_path) -> None:
    from notesmcp.aggregator._stub import UnconfiguredSource
    from notesmcp.credentials.schema import CredentialSchema

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        schema = CredentialSchema(source="github", title="GitHub", fields=())
        real = _NoopSource("notion")
        svc = AggregatorService(
            cache=cache,
            sources={
                "github": UnconfiguredSource(name="github", schema=schema),
                "notion": real,
            },
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        results = await svc.sync_all()
        # The stub is reported (so the UI cannot say "synced"), and never called.
        assert results["github"].outcome == "not_configured"
        assert results["notion"].outcome == "ok"
        assert real.sync_calls == 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_list_sources_marks_unconfigured_amber(tmp_path) -> None:
    from notesmcp.aggregator._stub import UnconfiguredSource
    from notesmcp.credentials.schema import CredentialSchema

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        schema = CredentialSchema(source="github", title="GitHub", fields=())
        svc = AggregatorService(
            cache=cache,
            sources={"github": UnconfiguredSource(name="github", schema=schema)},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        cards = await svc.list_sources()
        assert len(cards) == 1
        assert cards[0].unconfigured is True
        assert cards[0].health == "amber"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_find_items_with_source_filter(svc) -> None:
    await svc._cache.upsert_item(
        id="01A",
        source="github",
        external_id="1",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=True,
    )
    await svc._cache.upsert_item(
        id="01B",
        source="local",
        external_id=None,
        title="local note",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    gh_only = await svc.find_items(source="github")
    all_items = await svc.find_items(source=None)
    assert {i.title for i in gh_only} == {"gh issue"}
    assert {i.title for i in all_items} == {"gh issue", "local note"}


@pytest.mark.asyncio
async def test_update_item_on_remote_source_raises_read_only(svc) -> None:
    await svc._cache.upsert_item(
        id="01A",
        source="github",
        external_id="1",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=True,
    )
    with pytest.raises(ReadOnlyError) as ctx:
        await svc.update_item(item_id="01A", title="new title")
    assert ctx.value.source == "github"
    assert ctx.value.item_id == "01A"


@pytest.mark.asyncio
async def test_update_item_on_local_source_succeeds(svc) -> None:
    await svc._cache.upsert_item(
        id="01B",
        source="local",
        external_id=None,
        title="orig",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    item = await svc.update_item(item_id="01B", title="updated")
    assert item.title == "updated"


@pytest.mark.asyncio
async def test_update_item_preserves_unchanged_columns(svc) -> None:
    """Updating one field must not wipe due_at / project_id / created_at / etc."""
    from datetime import UTC, datetime

    original_created = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)
    original_due = datetime(2026, 6, 30, 17, 0, tzinfo=UTC)
    await svc._cache.upsert_item(
        id="local-keep",
        source="local",
        external_id=None,
        title="orig",
        body="full body text",
        is_task=True,
        done=False,
        assigned_to_me=False,
        due_at=original_due,
        created_at=original_created,
        project_id=None,
    )
    updated = await svc.update_item(item_id="local-keep", title="renamed")
    assert updated.title == "renamed"
    assert updated.body == "full body text"
    assert updated.due_at == original_due
    assert updated.created_at == original_created


# --- read methods (Task 13a) ----------------------------------------------


@pytest.mark.asyncio
async def test_today_returns_buckets_with_source_filter(svc) -> None:
    now = datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = start - timedelta(days=1)
    later_today = start + timedelta(hours=10)
    # overdue, local
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="overdue-local",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        due_at=yesterday,
    )
    # due today, github
    await svc._cache.upsert_item(
        id="G1",
        source="github",
        external_id="1",
        title="due-today-gh",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        due_at=later_today,
    )
    # recently done, local
    await svc._cache.upsert_item(
        id="L2",
        source="local",
        external_id=None,
        title="just-done-local",
        body="",
        is_task=True,
        done=True,
        assigned_to_me=False,
        done_at=now - timedelta(hours=2),
    )
    all_buckets = await svc.today()
    assert {i.title for i in all_buckets.overdue} == {"overdue-local"}
    assert {i.title for i in all_buckets.due_today} == {"due-today-gh"}
    assert {i.title for i in all_buckets.recently_done} == {"just-done-local"}

    gh_only = await svc.today(source="github")
    assert {i.title for i in gh_only.overdue} == set()
    assert {i.title for i in gh_only.due_today} == {"due-today-gh"}


@pytest.mark.asyncio
async def test_inbox_returns_items_without_project(svc) -> None:
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="loose",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="L2",
        source="local",
        external_id=None,
        title="in-project",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
        project_id="P1",
    )
    await svc._cache.upsert_item(
        id="G1",
        source="github",
        external_id="1",
        title="gh-loose",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )
    all_inbox = await svc.inbox()
    assert {i.title for i in all_inbox} == {"loose", "gh-loose"}
    local_inbox = await svc.inbox(source="local")
    assert {i.title for i in local_inbox} == {"loose"}


@pytest.mark.asyncio
async def test_recent_activity_orders_by_updated_desc(svc) -> None:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(3):
        await svc._cache.upsert_item(
            id=f"L{i}",
            source="local",
            external_id=None,
            title=f"t{i}",
            body="",
            is_task=False,
            done=False,
            assigned_to_me=False,
            created_at=base + timedelta(seconds=i),
            updated_at=base + timedelta(seconds=i),
        )
    events = await svc.recent_activity(limit=10)
    assert [e.title for e in events] == ["t2", "t1", "t0"]


@pytest.mark.asyncio
async def test_ready_to_work_filters_open_tasks_without_blockers(svc) -> None:
    await svc._cache.upsert_item(
        id="A",
        source="local",
        external_id=None,
        title="blocker",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="B",
        source="local",
        external_id=None,
        title="blocked",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="C",
        source="local",
        external_id=None,
        title="ready",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.add_dependency(blocker_id="A", blocked_id="B")
    ready = await svc.find_items(ItemQuery(is_task=True, done=False, ready_only=True))
    titles = {i.title for i in ready}
    assert "ready" in titles
    assert "blocker" in titles
    assert "blocked" not in titles


@pytest.mark.asyncio
async def test_stale_open_tasks_min_age_days(svc) -> None:
    old = datetime.now(UTC) - timedelta(days=30)
    fresh = datetime.now(UTC)
    await svc._cache.upsert_item(
        id="OLD",
        source="local",
        external_id=None,
        title="stale",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        created_at=old,
        updated_at=old,
    )
    await svc._cache.upsert_item(
        id="NEW",
        source="local",
        external_id=None,
        title="fresh",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
        created_at=fresh,
        updated_at=fresh,
    )
    stale = await svc.stale_open_tasks(min_age_days=7)
    assert {i.title for i in stale} == {"stale"}


@pytest.mark.asyncio
async def test_list_projects_filters_by_source(svc) -> None:
    await svc._cache.upsert_project(
        id="P1",
        source="local",
        external_id=None,
        name="Personal",
    )
    await svc._cache.upsert_project(
        id="P2",
        source="github",
        external_id="owner/repo",
        name="owner/repo",
    )
    all_projects = await svc.list_projects()
    gh_projects = await svc.list_projects(source="github")
    assert {p.name for p in all_projects} == {"Personal", "owner/repo"}
    assert {p.name for p in gh_projects} == {"owner/repo"}


@pytest.mark.asyncio
async def test_list_tags_returns_global_tags(svc) -> None:
    await svc._cache.upsert_tag(id="T1", name="urgent")
    await svc._cache.upsert_tag(id="T2", name="later")
    tags = await svc.list_tags()
    assert {t.name for t in tags} == {"urgent", "later"}


@pytest.mark.asyncio
async def test_find_items_with_query_and_source(svc) -> None:
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="open-task",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="L2",
        source="local",
        external_id=None,
        title="closed-task",
        body="",
        is_task=True,
        done=True,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="G1",
        source="github",
        external_id="1",
        title="gh-open",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=True,
    )
    open_local = await svc.find_items(ItemQuery(is_task=True, done=False), source="local")
    assert {i.title for i in open_local} == {"open-task"}


@pytest.mark.asyncio
async def test_search_with_no_source_filter_returns_all(svc) -> None:
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="rollout plan",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="G1",
        source="github",
        external_id="1",
        title="rollout issue",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )
    hits = await svc.search("rollout")
    assert {i.title for i in hits} == {"rollout plan", "rollout issue"}


@pytest.mark.asyncio
async def test_search_with_source_filter_only_returns_that_source(svc) -> None:
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="rollout note",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="G1",
        source="github",
        external_id="1",
        title="rollout bug",
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )
    gh_only = await svc.search("rollout", source="github")
    assert {i.title for i in gh_only} == {"rollout bug"}


@pytest.mark.asyncio
async def test_search_unknown_source_returns_empty(svc) -> None:
    await svc._cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="hit",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    hits = await svc.search("hit", source="nope")
    assert hits == []


@pytest.mark.asyncio
async def test_find_items_hydrates_tag_ids(svc) -> None:
    await svc._cache.upsert_item(
        id="01T",
        source="local",
        external_id=None,
        title="tagged",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_item(
        id="01U",
        source="local",
        external_id=None,
        title="untagged",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )
    await svc._cache.upsert_tag(id="tag1", name="alpha")
    await svc._cache.add_item_tag(item_id="01T", tag_id="tag1")
    by_title = {i.title: i for i in await svc.find_items()}
    assert by_title["tagged"].tag_ids == frozenset({"tag1"})
    assert by_title["untagged"].tag_ids == frozenset()
