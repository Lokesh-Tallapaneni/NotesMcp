from __future__ import annotations

import copy

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.azure.source import AzureSource, _extract_relations
from tests.databases import make_cache
from tests.providers._context import source_context

_API = "https://dev.azure.com/orgX/projectY/_apis/wit/workItems"


def _relation(rel: str, az_id: int) -> dict[str, object]:
    return {"rel": rel, "url": f"{_API}/{az_id}", "attributes": {}}


def _work_item(az_id: int, *relations: dict[str, object]) -> dict[str, object]:
    return {
        "id": az_id,
        "fields": {
            "System.Title": f"Item {az_id}",
            "System.State": "Active",
            "System.CreatedDate": "2026-06-01T00:00:00Z",
            "System.ChangedDate": "2026-06-02T00:00:00Z",
        },
        "relations": list(relations),
    }


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _sync(cache: UnifiedCache, work_items: list[dict[str, object]]) -> None:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    src = AzureSource(source_context(cache, "azure", settings))
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        mock.get("/orgX/projectY/_apis/wit/fields").mock(
            return_value=Response(200, json={"value": []})
        )
        mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
            return_value=Response(200, json={"value": []})
        )
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(
                200,
                json={
                    "asOf": "2099-01-01T00:00:00Z",
                    "workItems": [{"id": int(w["id"])} for w in work_items],
                },  # type: ignore[call-overload]
            )
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": work_items})
        )
        mock.get("/orgX/projectY/_apis/wit/recyclebin").mock(
            return_value=Response(200, json={"count": 0, "value": []})
        )
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"


async def _id(cache: UnifiedCache, az_id: int) -> str:
    row = await cache.get_item_by_external(source="azure", external_id=str(az_id))
    assert row is not None
    return str(row["id"])


def test_extract_relations_maps_each_relation_type() -> None:
    wi = _work_item(
        10,
        _relation("System.LinkTypes.Hierarchy-Reverse", 900),
        _relation("System.LinkTypes.Dependency-Reverse", 11),
        _relation("System.LinkTypes.Dependency-Forward", 12),
        _relation("System.LinkTypes.Related", 13),
        _relation("System.LinkTypes.Duplicate-Forward", 14),
        {"rel": "ArtifactLink", "url": "vstfs:///Git/PullRequestId/abc", "attributes": {}},
    )
    refs = _extract_relations(wi, "orgX", "projectY")
    assert refs.parent is not None and refs.parent.external_id == "900"
    assert {r.external_id for r in refs.blocked_by} == {"11"}
    assert {r.external_id for r in refs.blocks} == {"12"}
    assert {(r.external_id, k.value) for r, k in refs.links} == {
        ("13", "related_to"),
        ("14", "duplicates"),
    }


async def test_sync_stores_parent_blockers_and_unsynced_placeholder(cache: UnifiedCache) -> None:
    await _sync(
        cache,
        [
            _work_item(
                10,
                _relation("System.LinkTypes.Hierarchy-Reverse", 900),
                _relation("System.LinkTypes.Dependency-Reverse", 11),
            ),
            _work_item(11, _relation("System.LinkTypes.Dependency-Forward", 10)),
        ],
    )
    child, blocker = await _id(cache, 10), await _id(cache, 11)
    epic_row = await cache.get_item_by_external(source="azure", external_id="900")
    assert epic_row is not None and epic_row["is_placeholder"] == 1
    assert epic_row["title"] == "Azure #900"
    assert epic_row["external_url"] == "https://dev.azure.com/orgX/projectY/_workitems/edit/900"
    child_row = await cache.get_item_row(child)
    assert child_row is not None and child_row["parent_item_id"] == epic_row["id"]
    assert await cache.list_blockers(item_id=child) == [blocker]
    listed = {r["id"] for r in await cache.find_item_rows(source="azure")}
    assert epic_row["id"] not in listed
    assert listed == {child, blocker}


async def test_placeholder_becomes_real_item_when_it_syncs(cache: UnifiedCache) -> None:
    await _sync(cache, [_work_item(10, _relation("System.LinkTypes.Hierarchy-Reverse", 900))])
    placeholder = await cache.get_item_by_external(source="azure", external_id="900")
    assert placeholder is not None
    await _sync(cache, [_work_item(900)])
    real = await cache.get_item_by_external(source="azure", external_id="900")
    assert real is not None
    assert real["id"] == placeholder["id"]
    assert real["is_placeholder"] == 0
    assert real["title"] == "Item 900"


async def test_resync_removes_dropped_provider_edges_but_keeps_user_edges(
    cache: UnifiedCache,
) -> None:
    first = [
        _work_item(10, _relation("System.LinkTypes.Dependency-Reverse", 11)),
        _work_item(11, _relation("System.LinkTypes.Dependency-Forward", 10)),
        _work_item(20),
    ]
    await _sync(cache, first)
    item, user_blocker = await _id(cache, 10), await _id(cache, 20)
    await cache.add_dependency(blocker_id=user_blocker, blocked_id=item)
    second = copy.deepcopy(first)
    second[0]["relations"] = []
    second[1]["relations"] = []
    await _sync(cache, second)
    assert await cache.list_blockers(item_id=item) == [user_blocker]
