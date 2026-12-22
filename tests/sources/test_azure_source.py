from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.providers.contract import SyncResult
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context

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
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _install_probe_mocks(mock: respx.MockRouter) -> None:
    mock.get("/orgX/projectY/_apis/wit/fields").mock(return_value=Response(200, json={"value": []}))
    mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
        return_value=Response(200, json=_TASK_STATES)
    )
    # Nothing deleted: a resync between full listings reads only the recycle bin.
    mock.get("/orgX/projectY/_apis/wit/recyclebin").mock(
        return_value=Response(200, json={"count": 0, "value": []})
    )


@pytest.mark.asyncio
async def test_azure_sync_upserts_assigned_to_me(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    src = AzureSource(source_context(cache, "azure", settings))
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 42}]}
            )
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [_WORK_ITEM]})
        )
        result = await src.sync(since=None, identity="user@example.com")
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    rows = await cache.find_item_rows(source="azure")
    assert len(rows) == 1
    assert rows[0]["external_id"] == "42"
    assert rows[0]["assigned_to_me"] == 1
    # external_url is now the human-facing /_workitems/edit URL, not the API
    # endpoint; the latter renders JSON in a browser tab.
    assert rows[0]["external_url"] == "https://dev.azure.com/orgX/projectY/_workitems/edit/42"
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
    settings.azure_token = SecretStr("pat_test")
    src = AzureSource(source_context(cache, "azure", settings))
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 42}]}
            )
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [work_item]})
        )
        result = await src.sync(since=None, identity="user@example.com")
    assert result.outcome == "ok"
    rows = await cache.find_item_rows(source="azure")
    assert len(rows) == 1
    assert rows[0]["assigned_to_me"] == 0
    assert rows[0]["done"] == 1


@pytest.mark.asyncio
async def test_azure_sync_extracts_metadata_and_tags(cache: UnifiedCache) -> None:
    """Upstream metadata lands in raw_payload; System.Tags become real tags."""
    import json as _json

    rich_fields = {
        **_WORK_ITEM["fields"],  # type: ignore[dict-item]
        "System.Tags": "ui; security; p0",
        "System.AreaPath": "BE04\\Frontend",
        "System.IterationPath": "BE04\\Sprint 14",
        "System.WorkItemType": "Bug",
        "System.Reason": "New defect reported",
        "Microsoft.VSTS.Common.Priority": 1,
        "Microsoft.VSTS.Common.Severity": "2 - High",
        "System.CreatedBy": {
            "displayName": "Reporter Person",
            "uniqueName": "reporter@example.com",
        },
    }
    work_item = {**_WORK_ITEM, "fields": rich_fields, "rev": 17}
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    src = AzureSource(source_context(cache, "azure", settings))
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 42}]}
            )
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [work_item]})
        )
        await src.sync(since=None, identity="user@example.com")
    rows = await cache.find_item_rows(source="azure")
    meta = _json.loads(str(rows[0]["raw_payload"]))
    assert meta["state"] == "Active"
    assert meta["work_item_type"] == "Bug"
    assert meta["priority"] == 1
    assert meta["area_path"] == "BE04\\Frontend"
    assert meta["iteration_path"] == "BE04\\Sprint 14"
    assert meta["severity"] == "2 - High"
    assert meta["reason"] == "New defect reported"
    assert meta["revision"] == 17
    assert meta["assignee"] == {
        "displayName": "Test User",
        "uniqueName": "user@example.com",
    }
    assert meta["created_by"]["displayName"] == "Reporter Person"
    # Tags from System.Tags get upserted and linked.
    item_tags = await cache.get_item_tag_ids(str(rows[0]["id"]))
    assert len(item_tags) == 3
    all_tag_names = sorted(t["name"] for t in await cache.list_tag_rows())
    assert all_tag_names == ["p0", "security", "ui"]


@pytest.mark.asyncio
async def test_azure_sync_skips_empty_tags(cache: UnifiedCache) -> None:
    """Empty / whitespace-only pieces in System.Tags don't create blank tags."""
    work_item = {
        **_WORK_ITEM,
        "fields": {
            **_WORK_ITEM["fields"],  # type: ignore[dict-item]
            "System.Tags": "; ; valid ; ",
        },
    }
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    src = AzureSource(source_context(cache, "azure", settings))
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 42}]}
            )
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [work_item]})
        )
        await src.sync(since=None, identity="user@example.com")
    names = sorted(t["name"] for t in await cache.list_tag_rows())
    assert names == ["valid"]


@pytest.mark.asyncio
async def test_a_synced_work_item_keeps_its_attached_files(cache: UnifiedCache) -> None:
    """The sync stores what the item view lists: attached files, not the other relations."""
    import json as _json

    from notesmcp.sources._remote_attachments import remote_attachments

    guid = "0b8c3d52-6f1e-4a47-9f0a-2b7c1d9e8f10"
    work_item = {
        **_WORK_ITEM,
        "relations": [
            {
                "rel": "AttachedFile",
                "url": f"https://dev.azure.com/orgX/_apis/wit/attachments/{guid}",
                "attributes": {"name": "flow.png", "resourceSize": 10, "comment": "x" * 500},
            },
            {
                "rel": "System.LinkTypes.Hierarchy-Reverse",
                "url": "https://dev.azure.com/orgX/_apis/wit/workItems/7",
                "attributes": {"isLocked": False},
            },
        ],
    }
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    src = AzureSource(source_context(cache, "azure", settings))
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 42}]}
            )
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [work_item]})
        )
        await src.sync(since=None, identity="user@example.com")
    [row] = await cache.find_item_rows(source="azure")
    stored = _json.loads(str(row["raw_payload"]))
    [one] = remote_attachments("azure", stored)
    assert one["name"] == "flow.png" and one["size"] == 10 and guid in one["href"]
    # Only the attached files are kept, and only the parts the list shows.
    assert "Hierarchy" not in row["raw_payload"] and "comment" not in row["raw_payload"]
