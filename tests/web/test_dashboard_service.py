from __future__ import annotations

import asyncio
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio

from notesmcp.config import Settings
from notesmcp.core.services import ItemService
from notesmcp.web.dashboard import (
    BackendCard,
    DashboardService,
    DashboardView,
    KPIStrip,
    format_relative_time,
)
from tests.core.fake_adapter import FakeAdapter


def test_format_relative_time_seconds() -> None:
    now = datetime(2026, 6, 13, 12, 0, tzinfo=UTC)
    assert format_relative_time(now - timedelta(seconds=20), now=now) == "just now"
    assert format_relative_time(now - timedelta(minutes=4), now=now) == "4m ago"
    assert format_relative_time(now - timedelta(hours=2), now=now) == "2h ago"
    assert format_relative_time(now - timedelta(days=3), now=now) == "3d ago"


def test_backend_card_dataclass_is_frozen() -> None:
    card = BackendCard(
        backend="sqlite",
        identity_label="notesmcp.db",
        is_remote=False,
        last_sync_at=None,
        last_sync_age_label=None,
        ratelimit_remaining=None,
        syncing=False,
        is_stale=False,
    )
    with pytest.raises(FrozenInstanceError):
        card.backend = "other"  # type: ignore[misc]


def test_kpi_strip_holds_counts() -> None:
    k = KPIStrip(items=10, open_tasks=4, projects=2, tags=5, overdue=1)
    assert k.items == 10 and k.overdue == 1


def test_dashboard_view_groups_sections() -> None:
    assert DashboardView.__dataclass_fields__.keys() >= {
        "backend",
        "kpis",
        "backlog",
        "recent",
        "projects",
        "tags",
        "is_empty",
    }


def test_format_relative_time_future_clamps_to_just_now() -> None:
    now = datetime(2026, 6, 13, 12, 0, tzinfo=UTC)
    assert format_relative_time(now + timedelta(seconds=10), now=now) == "just now"


@pytest_asyncio.fixture
async def populated_svc() -> ItemService:
    a = FakeAdapter()
    await a.open()
    await a.migrate()
    svc = ItemService(adapter=a)
    await svc.add_item(title="alpha")
    await svc.add_item(title="bravo", is_task=True)
    return svc


async def test_build_view_empty_db() -> None:
    a = FakeAdapter()
    await a.open()
    await a.migrate()
    svc = ItemService(adapter=a)
    ds = DashboardService(service=svc, settings=Settings())
    view = await ds.build_view()
    assert view.is_empty is True
    assert view.kpis.items == 0
    assert view.backend.backend == "fake"
    assert view.backend.is_remote is False


async def test_build_view_populated_counts(populated_svc: ItemService) -> None:
    ds = DashboardService(service=populated_svc, settings=Settings())
    view = await ds.build_view()
    assert view.is_empty is False
    assert view.kpis.items >= 2
    assert view.kpis.open_tasks >= 1
    assert len(view.recent) >= 1


async def test_build_view_does_not_schedule_sync_for_local_backend(
    populated_svc: ItemService,
) -> None:
    ds = DashboardService(service=populated_svc, settings=Settings())
    view = await ds.build_view()
    assert view.backend.syncing is False
    assert ds._sync_lock.locked() is False


async def test_dashboard_service_sync_serialises_with_background() -> None:
    """Foreground ds.sync() waits if the background sync holds the lock."""

    class _GatedRemoteAdapter(FakeAdapter):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__()
            self.gate = asyncio.Event()
            self.sync_running = False
            self.concurrent_observed = False

        async def backend_info(self) -> dict:  # type: ignore[override]
            return {"backend": "fake-remote", "identity": {"x": "y"}, "is_remote": True}

        async def sync_status(self) -> dict:  # type: ignore[no-untyped-def]
            return {"last_sync_at": datetime.now(UTC) - timedelta(hours=1)}

        async def sync(self) -> None:  # type: ignore[override]
            if self.sync_running:
                self.concurrent_observed = True
            self.sync_running = True
            await self.gate.wait()
            self.sync_running = False

    a = _GatedRemoteAdapter()
    await a.open()
    await a.migrate()
    svc = ItemService(adapter=a)
    ds = DashboardService(service=svc, settings=Settings())

    # build_view kicks off background sync (stale) — leave it pending.
    view = await ds.build_view()
    assert view.backend.is_remote

    # Foreground sync: should wait, not run concurrently.
    foreground = asyncio.create_task(ds.sync())
    await asyncio.sleep(0)  # let foreground start waiting
    a.gate.set()  # release background
    await foreground
    # adapter.sync was entered twice (background then foreground), but
    # concurrent_observed never tripped — the lock serialised them.
    assert a.concurrent_observed is False


async def test_build_view_lock_prevents_double_sync() -> None:
    """Two concurrent build_view() calls schedule at most one sync."""

    class _StaleRemoteAdapter(FakeAdapter):  # type: ignore[misc]
        def __init__(self) -> None:
            super().__init__()
            self.sync_calls = 0
            self.gate = asyncio.Event()

        async def backend_info(self) -> dict:  # type: ignore[override]
            return {"backend": "fake-remote", "identity": {"x": "y"}, "is_remote": True}

        async def sync_status(self) -> dict:  # type: ignore[no-untyped-def]
            return {"last_sync_at": datetime.now(UTC) - timedelta(hours=1)}

        async def sync(self) -> None:  # type: ignore[override]
            self.sync_calls += 1
            await self.gate.wait()

    a = _StaleRemoteAdapter()
    await a.open()
    await a.migrate()
    svc = ItemService(adapter=a)
    ds = DashboardService(service=svc, settings=Settings())
    v1, v2 = await asyncio.gather(ds.build_view(), ds.build_view())
    # Both views returned synchronously; one or zero syncs may be in flight.
    await asyncio.sleep(0)
    a.gate.set()
    await asyncio.sleep(0)
    assert a.sync_calls <= 1
    assert v1 is not None
    assert v2 is not None


async def test_build_view_parses_string_last_sync_at() -> None:
    """Real adapters return last_sync_at as an ISO-8601 str (from sqlite cache).

    Regression for a previously silently passing bug where build_view tried
    `now - str` and crashed at runtime even though tests passed.
    """
    from datetime import timedelta

    class _RemoteStrAdapter(FakeAdapter):  # type: ignore[misc]
        async def backend_info(self) -> dict:  # type: ignore[override]
            return {"backend": "fake-remote", "identity": {}, "is_remote": True}

        async def sync_status(self) -> dict:  # type: ignore[no-untyped-def]
            # Real adapters serialise to ISO strings — verify dashboard handles it.
            return {
                "last_sync_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
                "ratelimit_remaining": 4800,
            }

        async def sync(self) -> None:  # type: ignore[override]
            pass

    a = _RemoteStrAdapter()
    await a.open()
    await a.migrate()
    svc = ItemService(adapter=a)
    ds = DashboardService(service=svc, settings=Settings())
    view = await ds.build_view()  # must not raise
    assert view.backend.last_sync_age_label is not None
    assert view.backend.is_stale is False  # 5min < 10min threshold


async def test_build_view_with_only_archived_items_is_not_empty() -> None:
    """is_empty must be False when only archived items exist — they appear in recent."""
    a = FakeAdapter()
    await a.open()
    await a.migrate()
    svc = ItemService(adapter=a)
    item = await svc.add_item(title="archived-one")
    await svc.archive_item(item.id)
    ds = DashboardService(service=svc, settings=Settings())
    view = await ds.build_view()
    assert view.kpis.items == 0
    assert len(view.recent) >= 1
    assert view.is_empty is False


async def test_backlog_buckets_are_mutually_exclusive() -> None:
    a = FakeAdapter()
    await a.open()
    await a.migrate()
    svc = ItemService(adapter=a)
    overdue = await svc.add_item(
        title="late", is_task=True, due_at=datetime.now(UTC) - timedelta(days=2)
    )
    await svc.add_item(title="free", is_task=True)
    view = await DashboardService(service=svc, settings=Settings()).build_view()
    buckets = [
        {r.id for r in group}
        for group in (
            view.backlog.overdue,
            view.backlog.due_today,
            view.backlog.ready_to_work,
            view.backlog.stale,
        )
    ]
    assert str(overdue.id) in buckets[0]
    assert sum(str(overdue.id) in b for b in buckets) == 1
