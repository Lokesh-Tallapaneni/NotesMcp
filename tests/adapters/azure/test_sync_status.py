"""Tests for AzureDevOpsAdapter.sync_status() diagnostic helper."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter

pytestmark = pytest.mark.asyncio


async def test_sync_status_reports_empty_cache(adapter: AzureDevOpsAdapter) -> None:
    status = await adapter.sync_status()
    assert status["backend"] == "azure"
    assert status["org"] == "myorg"
    assert status["project"] == "myproj"
    assert status["items_cached"] == 0
    assert status["projects_cached"] == 0
    assert status["tags_cached"] == 0
    assert status["last_sync_at"] is None


async def test_sync_status_after_sync(
    adapter: AzureDevOpsAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get("/wit/classificationnodes/areas").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": 1,
                "name": "myproj",
                "children": [{"id": 2, "name": "Backend", "children": []}],
            },
        )
    )
    respx_mock.post("/wit/wiql").mock(
        return_value=httpx.Response(200, json={"workItems": [{"id": 101}]})
    )
    respx_mock.get("/wit/workitems").mock(
        return_value=httpx.Response(
            200,
            json={
                "value": [
                    {
                        "id": 101,
                        "fields": {
                            "System.Title": "Item 101",
                            "System.Description": "",
                            "System.State": "To Do",
                            "System.AreaPath": "myproj\\Backend",
                            "System.CreatedDate": "2026-05-20T10:00:00Z",
                            "System.ChangedDate": "2026-05-20T11:00:00Z",
                        },
                    }
                ]
            },
        )
    )
    await adapter.sync()
    status = await adapter.sync_status()
    assert status["items_cached"] == 1
    assert status["projects_cached"] == 1
    assert status["last_sync_at"] is not None


async def test_sync_status_no_api_call(adapter: AzureDevOpsAdapter) -> None:
    # No additional HTTP routes registered — must not raise.
    status = await adapter.sync_status()
    assert status["backend"] == "azure"
