from __future__ import annotations

import pytest
import respx
from httpx import Response

from notesmcp.aggregator.provider import SyncResult
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.azure import AzureSource

_WORK_ITEM: dict[str, object] = {
    "id": 42,
    "url": "https://dev.azure.com/orgX/projectY/_apis/wit/workItems/42",
    "fields": {
        "System.Title": "Hello",
        "System.WorkItemType": "Task",
        "System.State": "Active",
        "System.Description": "World",
        "System.AssignedTo": {
            "displayName": "Test User",
            "uniqueName": "user@example.com",
        },
        "System.CreatedDate": "2026-06-01T00:00:00Z",
        "System.ChangedDate": "2026-06-02T00:00:00Z",
    },
}

# Azure DevOps Task states with a "Completed" category. The legacy adapter
# discovers these dynamically; tests mock the same endpoint so the source
# sees a realistic shape.
_TASK_STATES = {
    "value": [
        {"name": "New", "category": "Proposed"},
        {"name": "Active", "category": "InProgress"},
        {"name": "Closed", "category": "Completed"},
    ]
}


@pytest.fixture
async def cache(tmp_path):
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _install_probe_mocks(mock: respx.MockRouter) -> None:
    mock.get("/orgX/projectY/_apis/wit/fields").mock(return_value=Response(200, json={"value": []}))
    mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
        return_value=Response(200, json=_TASK_STATES)
    )


@pytest.mark.asyncio
async def test_azure_sync_upserts_assigned_to_me(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = "pat_test"
    src = AzureSource(cache=cache, settings=settings)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(200, json={"workItems": [{"id": 42}]})
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [_WORK_ITEM]})
        )
        result = await src.sync(since=None, identity="user@example.com")
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    rows = await cache.find_items_raw(source="azure")
    assert len(rows) == 1
    assert rows[0]["external_id"] == "42"
    assert rows[0]["assigned_to_me"] == 1
    assert rows[0]["external_url"] == _WORK_ITEM["url"]
    assert rows[0]["title"] == "Hello"
    assert rows[0]["body"] == "World"
    assert rows[0]["done"] == 0


@pytest.mark.asyncio
async def test_azure_sync_not_assigned_marks_zero(cache: UnifiedCache) -> None:
    work_item = {
        **_WORK_ITEM,
        "fields": {
            **_WORK_ITEM["fields"],  # type: ignore[dict-item]
            "System.AssignedTo": {
                "displayName": "Someone Else",
                "uniqueName": "someone@example.com",
            },
            "System.State": "Closed",
        },
    }
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = "pat_test"
    src = AzureSource(cache=cache, settings=settings)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(200, json={"workItems": [{"id": 42}]})
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [work_item]})
        )
        result = await src.sync(since=None, identity="user@example.com")
    assert result.outcome == "ok"
    rows = await cache.find_items_raw(source="azure")
    assert len(rows) == 1
    assert rows[0]["assigned_to_me"] == 0
    assert rows[0]["done"] == 1
