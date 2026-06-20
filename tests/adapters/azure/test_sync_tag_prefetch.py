"""Regression: _sync_workitems prefetches the tag map once instead of per-tag."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.models import ItemQuery

pytestmark = pytest.mark.asyncio


def _wi(az_id: int, tags: list[str]) -> dict:
    return {
        "id": az_id,
        "fields": {
            "System.Title": f"Item {az_id}",
            "System.Description": "",
            "System.State": "To Do",
            "System.AreaPath": "myproj",
            "System.CreatedDate": "2026-05-20T10:00:00Z",
            "System.ChangedDate": "2026-05-20T11:00:00Z",
            "System.Tags": "; ".join(tags),
        },
    }


async def test_sync_prefetches_tag_map_once(
    adapter: AzureDevOpsAdapter,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tag lookups during work-item ingest must use the prefetched map."""
    areas = {"id": 1, "name": "myproj", "path": "\\myproj\\Area", "children": []}
    respx_mock.get("/wit/classificationnodes/areas").mock(
        return_value=httpx.Response(200, json=areas)
    )
    work_items = [
        _wi(101, ["alpha", "beta"]),
        _wi(102, ["alpha", "gamma"]),
        _wi(103, ["beta", "delta"]),
    ]
    respx_mock.post("/wit/wiql").mock(
        return_value=httpx.Response(
            200,
            json={"workItems": [{"id": w["id"]} for w in work_items]},
        )
    )
    respx_mock.get("/wit/workitems").mock(
        return_value=httpx.Response(200, json={"value": work_items})
    )

    list_tag_calls = 0
    get_tag_id_calls = 0
    original_list = adapter._cache.list_tag_rows
    original_get_id = adapter._cache.get_tag_id_by_name

    async def counted_list_tag_rows() -> list[dict]:
        nonlocal list_tag_calls
        list_tag_calls += 1
        return await original_list()

    async def counted_get_tag_id_by_name(name: str) -> str | None:
        nonlocal get_tag_id_calls
        get_tag_id_calls += 1
        return await original_get_id(name)

    monkeypatch.setattr(adapter._cache, "list_tag_rows", counted_list_tag_rows)
    monkeypatch.setattr(adapter._cache, "get_tag_id_by_name", counted_get_tag_id_by_name)

    await adapter.sync()

    # One prefetch covers all (item, tag) pairs.
    assert list_tag_calls == 1
    # No per-(item, tag) DB lookups: the in-memory map plus per-new-tag upsert
    # (which does not call get_tag_id_by_name) handle everything.
    assert get_tag_id_calls == 0

    # Sanity: tags applied; new tags discovered during the loop also stick.
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 3
    by_title = {it.title: it for it in items}
    assert len(by_title["Item 101"].tag_ids) == 2
    assert len(by_title["Item 102"].tag_ids) == 2
    assert len(by_title["Item 103"].tag_ids) == 2
    # All four distinct tags should be cached.
    tags = await adapter.list_tags()
    assert {t.name for t in tags} == {"alpha", "beta", "gamma", "delta"}
