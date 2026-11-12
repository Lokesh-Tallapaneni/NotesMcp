"""Tool-level tests for todoist_sync and todoist_sync_status."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.todoist import TodoistAdapter
from notesmcp.core.errors import AdapterError
from notesmcp.core.services import ItemService
from notesmcp.web.routes.backends import HANDLERS
from tests.core.fake_adapter import FakeAdapter

todoist_sync, todoist_sync_status = HANDLERS["todoist"]

pytestmark = pytest.mark.asyncio


def _clock() -> datetime:
    return datetime(2026, 5, 19, 12, 0, tzinfo=UTC)


_EMPTY_SYNC = {
    "sync_token": "t0",
    "full_sync": True,
    "items": [],
    "projects": [],
    "labels": [],
    "sections": [],
    "temp_id_mapping": {},
    "sync_status": {},
}


@pytest_asyncio.fixture
async def td_svc(tmp_path: Path) -> AsyncIterator[ItemService]:
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        # Auth probe + any subsequent sync calls return an empty body.
        mock.post("/api/v1/sync", name="post").mock(
            return_value=httpx.Response(
                200,
                json=_EMPTY_SYNC,
                headers={"X-RateLimit-Remaining": "449"},
            )
        )
        adapter = TodoistAdapter(
            token="td_test",
            cache_path=tmp_path / "td.db",
        )
        await adapter.open()
        try:
            yield ItemService(adapter=adapter, clock=_clock)
        finally:
            await adapter.close()


@pytest_asyncio.fixture
async def fake_svc() -> ItemService:
    return ItemService(adapter=FakeAdapter(), clock=_clock)


async def test_todoist_sync_dispatches_to_adapter(td_svc: ItemService) -> None:
    result = (await todoist_sync(td_svc)).model_dump()
    assert result["ok"] is True
    assert "duration_ms" in result
    assert isinstance(result["duration_ms"], int)


async def test_todoist_sync_status_returns_diagnostic_snapshot(
    td_svc: ItemService,
) -> None:
    status = (await todoist_sync_status(td_svc)).model_dump()
    assert status["backend"] == "todoist"
    assert status["items_cached"] == 0
    assert status["projects_cached"] == 0
    assert status["labels_cached"] == 0
    assert "ratelimit_remaining" in status
    assert "last_sync_at" in status
    assert "sync_token" in status


async def test_todoist_sync_rejects_non_todoist_backend(
    fake_svc: ItemService,
) -> None:
    with pytest.raises(AdapterError) as ei:
        await todoist_sync(fake_svc)
    assert ei.value.backend == "todoist"


async def test_todoist_sync_status_rejects_non_todoist_backend(
    fake_svc: ItemService,
) -> None:
    with pytest.raises(AdapterError) as ei:
        await todoist_sync_status(fake_svc)
    assert ei.value.backend == "todoist"
