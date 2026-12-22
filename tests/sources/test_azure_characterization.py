"""Azure behaviours the legacy adapter tests asserted, checked on AzureSource and UnifiedCache."""

from __future__ import annotations

import copy
import json

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_azure_source import _WORK_ITEM

_BASE = "https://dev.azure.com"
_FIELDS = "/orgX/projectY/_apis/wit/fields"
_STATES = "/orgX/projectY/_apis/wit/workitemtypes/Task/states"
_WIQL = "/orgX/projectY/_apis/wit/wiql"
_RECYCLE_BIN = "/orgX/projectY/_apis/wit/recyclebin"
_ITEMS = "/orgX/projectY/_apis/wit/workitems"


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _azure(cache: UnifiedCache) -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    return AzureSource(source_context(cache, "azure", settings))


def _states(*pairs: tuple[str, str]) -> dict[str, object]:
    return {"value": [{"name": name, "category": category} for name, category in pairs]}


_TODO_DONE = _states(("To Do", "Proposed"), ("Doing", "InProgress"), ("Done", "Completed"))


def _item(az_id: int = 42, /, **fields: object) -> dict[str, object]:
    item = copy.deepcopy(_WORK_ITEM)
    item["id"] = az_id
    item["fields"] = {**item["fields"], **fields}  # type: ignore[dict-item]
    return item


def _upstream(
    items: list[dict[str, object]], states: dict[str, object] = _TODO_DONE
) -> respx.MockRouter:
    mock = respx.mock(base_url=_BASE, assert_all_called=False)
    mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
    mock.get(_STATES).mock(return_value=Response(200, json=states))
    mock.post(_WIQL, name="wiql").mock(
        return_value=Response(
            200,
            json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": i["id"]} for i in items]},
        )
    )
    mock.get(_ITEMS).mock(return_value=Response(200, json={"value": items}))
    mock.get(_RECYCLE_BIN).mock(return_value=Response(200, json={"count": 0, "value": []}))
    return mock


async def _sync(src: AzureSource, items: list[dict[str, object]], **kw: object) -> None:
    with _upstream(items, **kw):  # type: ignore[arg-type]
        result = await src.sync(since=None, identity=None)
    assert result.outcome == "ok"


async def _row(cache: UnifiedCache, external_id: str = "42") -> dict[str, object]:
    row = await cache.get_item_by_external(source="azure", external_id=external_id)
    assert row is not None
    return row


async def _tag_names(cache: UnifiedCache, item_id: str) -> set[str]:
    names = {str(t["id"]): str(t["name"]) for t in await cache.list_tag_rows()}
    return {names[t] for t in await cache.get_item_tag_ids(item_id)}


# --- Done-state discovery (legacy test_azure_done_state_preference, test_adapter_lifecycle) ----


async def _mark_done_state(cache: UnifiedCache, states: dict[str, object]) -> str:
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
        mock.get(_STATES).mock(return_value=Response(200, json=states))
        patch = mock.patch(f"{_ITEMS}/42").mock(return_value=Response(200, json={}))
        await _azure(cache).mark_done(external_id="42", external_url=None)
    ops = json.loads(patch.calls.last.request.content)
    return str(ops[0]["value"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("completed", "expected"),
    [
        (("Resolved", "Closed"), "Closed"),
        (("Resolved", "Done"), "Done"),
    ],
)
async def test_mark_done_uses_the_discovered_completed_state(
    cache: UnifiedCache, completed: tuple[str, str], expected: str
) -> None:
    states = _states(("New", "Proposed"), *((name, "Completed") for name in completed))
    assert await _mark_done_state(cache, states) == expected


@pytest.mark.asyncio
async def test_mark_done_refuses_when_no_state_is_in_the_completed_category(
    cache: UnifiedCache,
) -> None:
    states = _states(("New", "Proposed"), ("Active", "InProgress"))
    with pytest.raises(ConfigError):
        await _mark_done_state(cache, states)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("states", "state", "done"),
    [
        (_TODO_DONE, "Done", 1),
        (_TODO_DONE, "Resolved", 0),
        (_states(("New", "Proposed"), ("Active", "InProgress")), "Resolved", 1),
        (_states(("New", "Proposed"), ("Active", "InProgress")), "Active", 0),
    ],
)
async def test_done_follows_the_discovered_states_or_the_default_set(
    cache: UnifiedCache, states: dict[str, object], state: str, done: int
) -> None:
    await _sync(_azure(cache), [_item(**{"System.State": state})], states=states)
    assert (await _row(cache))["done"] == done


# --- Incremental sync (legacy test_sync::test_second_sync_includes_changed_date_filter) -------


@pytest.mark.asyncio
async def test_a_later_sync_asks_only_for_items_changed_since_the_last_one(
    cache: UnifiedCache,
) -> None:
    src = _azure(cache)
    with _upstream([_item()]) as mock:
        await src.sync(since=None, identity=None)
        await src.sync(since=None, identity=None)
        queries = [json.loads(c.request.content)["query"] for c in mock.routes["wiql"].calls]
    assert "System.ChangedDate] >=" not in queries[0]
    assert "[System.ChangedDate] >= '2026-06-02T00:00:00Z'" in queries[2]


@pytest.mark.asyncio
async def test_a_changed_since_query_asks_azure_to_compare_times_not_dates(
    cache: UnifiedCache,
) -> None:
    """Without timePrecision Azure compares ChangedDate by day, so a resume re-reads the day."""
    src = _azure(cache)
    with _upstream([_item()]) as mock:
        await src.sync(since=None, identity=None)
        await src.sync(since=None, identity=None)
        calls = mock.routes["wiql"].calls
        queries = [json.loads(c.request.content)["query"] for c in calls]
        params = [dict(c.request.url.params) for c in calls]
    timed = [p for q, p in zip(queries, params, strict=True) if "ChangedDate] >=" in q]
    assert timed and all(p.get("timePrecision") == "true" for p in timed)
    assert "timePrecision" not in params[0]


# --- Projects (legacy test_sync area tests, test_create_conflict) ------------------------------


@pytest.mark.asyncio
async def test_every_work_item_links_to_one_project_row_for_the_azure_project(
    cache: UnifiedCache,
) -> None:
    await _sync(
        _azure(cache),
        [_item(42, **{"System.AreaPath": "projectY\\Backend"}), _item(43)],
    )
    projects = await cache.list_project_rows(source="azure")
    assert [(p["external_id"], p["name"]) for p in projects] == [("orgX/projectY", "projectY")]
    assert {(await _row(cache, e))["project_id"] for e in ("42", "43")} == {projects[0]["id"]}


@pytest.mark.asyncio
async def test_area_path_is_kept_as_metadata(cache: UnifiedCache) -> None:
    await _sync(_azure(cache), [_item(**{"System.AreaPath": "projectY\\Backend"})])
    meta = json.loads(str((await _row(cache))["raw_payload"]))
    assert meta["area_path"] == "projectY\\Backend"


# --- Tags (legacy test_sync::test_sync_replaces_tags, test_sync_tag_prefetch) ------------------


@pytest.mark.asyncio
async def test_tags_shared_by_several_work_items_are_created_once(cache: UnifiedCache) -> None:
    items = [
        _item(101, **{"System.Tags": "alpha; beta"}),
        _item(102, **{"System.Tags": "alpha; gamma"}),
        _item(103, **{"System.Tags": "beta; delta"}),
    ]
    await _sync(_azure(cache), items)
    assert sorted(str(t["name"]) for t in await cache.list_tag_rows()) == [
        "alpha",
        "beta",
        "delta",
        "gamma",
    ]
    for external_id in ("101", "102", "103"):
        assert len(await cache.get_item_tag_ids(str((await _row(cache, external_id))["id"]))) == 2


@pytest.mark.asyncio
async def test_a_resync_replaces_provider_tags_and_keeps_local_ones(cache: UnifiedCache) -> None:
    src = _azure(cache)
    await _sync(src, [_item(**{"System.Tags": "bug; urgent"})])
    item_id = str((await _row(cache))["id"])
    local = await cache.upsert_tag(id="tag-local", name="mine")
    await cache.add_item_tag(item_id=item_id, tag_id=local)
    await _sync(src, [_item(**{"System.Tags": "bug"})])
    assert await _tag_names(cache, item_id) == {"bug", "mine"}


# --- Row shape (legacy test_adapter_reads, test_sync::test_sync_preserves_local_only_fields) ---


@pytest.mark.asyncio
async def test_every_work_item_is_a_task(cache: UnifiedCache) -> None:
    await _sync(_azure(cache), [_item(**{"System.WorkItemType": "Bug"})])
    assert (await _row(cache))["is_task"] == 1


@pytest.mark.asyncio
async def test_due_date_follows_the_azure_field_on_every_sync(cache: UnifiedCache) -> None:
    src = _azure(cache)
    await _sync(src, [_item(**{"Microsoft.VSTS.Scheduling.DueDate": "2026-06-10T09:00:00Z"})])
    assert str((await _row(cache))["due_at"]).startswith("2026-06-10T09:00:00")
    await _sync(src, [_item()])
    assert (await _row(cache))["due_at"] is None


# --- Status and info (legacy test_sync_status, test_backend_info) ------------------------------


@pytest.mark.asyncio
async def test_status_before_any_sync_is_empty_and_makes_no_request(cache: UnifiedCache) -> None:
    with respx.mock(base_url=_BASE) as mock:
        status = _azure(cache).sync_state()
    assert not mock.calls
    assert status.last_sync_at is None
    assert status.last_error is None


@pytest.mark.asyncio
async def test_backend_info_names_the_org_and_project(cache: UnifiedCache) -> None:
    info = await _azure(cache).backend_info()
    assert info == {
        "backend": "azure",
        "identity": {"org": "orgX", "project": "projectY"},
        "is_remote": True,
    }
