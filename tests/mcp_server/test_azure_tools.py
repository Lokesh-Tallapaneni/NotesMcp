"""Tool-level tests for azure_sync and azure_sync_status."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.errors import AdapterError
from notesmcp.core.services import ItemService
from notesmcp.web.routes.backends import HANDLERS
from tests.core.fake_adapter import FakeAdapter

azure_sync, azure_sync_status = HANDLERS["azure"]

pytestmark = pytest.mark.asyncio

_BASE = "https://dev.azure.com/myorg/myproj/_apis"


def _clock() -> datetime:
    return datetime(2026, 5, 20, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def az_svc(tmp_path: Path) -> AsyncIterator[ItemService]:
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(200, json={"value": []})
        )
        mock.get("/wit/workitemtypes/Task/states", name="states").mock(
            return_value=httpx.Response(
                200,
                json={
                    "count": 1,
                    "value": [
                        {"name": "Done", "category": "Completed"},
                    ],
                },
            )
        )
        mock.get("/wit/classificationnodes/areas", name="areas").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": 1,
                    "name": "myproj",
                    "children": [],
                },
            )
        )
        mock.post("/wit/wiql", name="wiql").mock(
            return_value=httpx.Response(200, json={"workItems": []})
        )
        adapter = AzureDevOpsAdapter(
            org="myorg",
            project="myproj",
            token="pat",
            cache_path=tmp_path / "az.db",
        )
        await adapter.open()
        try:
            yield ItemService(adapter=adapter, clock=_clock)
        finally:
            await adapter.close()


@pytest_asyncio.fixture
async def fake_svc() -> ItemService:
    return ItemService(adapter=FakeAdapter(), clock=_clock)


async def test_azure_sync_dispatches(az_svc: ItemService) -> None:
    result = (await azure_sync(az_svc)).model_dump()
    assert result["ok"] is True
    assert isinstance(result["duration_ms"], int)


async def test_azure_sync_status_snapshot(az_svc: ItemService) -> None:
    status = (await azure_sync_status(az_svc)).model_dump()
    assert status["backend"] == "azure"
    assert status["items_cached"] == 0
    assert "last_sync_at" in status


async def test_azure_sync_rejects_non_azure_backend(fake_svc: ItemService) -> None:
    with pytest.raises(AdapterError) as ei:
        await azure_sync(fake_svc)
    assert ei.value.backend == "azure"


async def test_azure_sync_status_rejects_non_azure_backend(
    fake_svc: ItemService,
) -> None:
    with pytest.raises(AdapterError) as ei:
        await azure_sync_status(fake_svc)
    assert ei.value.backend == "azure"
