"""Azure: discovery retries, done_at mapping, import identity and the prune-skipped warning."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.azure import source as azure_module
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_azure_source import _TASK_STATES, _WORK_ITEM

_BASE = "https://dev.azure.com"
_FIELDS = "/orgX/projectY/_apis/wit/fields"
_STATES = "/orgX/projectY/_apis/wit/workitemtypes/Task/states"
_WIQL = "/orgX/projectY/_apis/wit/wiql"
_ITEMS = "/orgX/projectY/_apis/wit/workitems"
_BIN = "/orgX/projectY/_apis/wit/recyclebin"


@pytest.fixture
async def cache(tmp_path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _azure(cache: UnifiedCache, upn: str = "") -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    settings.azure_upn = upn
    return AzureSource(source_context(cache, "azure", settings))


def _item(state: str, **fields: object) -> dict[str, object]:
    item = copy.deepcopy(_WORK_ITEM)
    item["fields"] = {**item["fields"], "System.State": state, **fields}  # type: ignore[dict-item]
    return item


def _mock_listing(mock: respx.MockRouter, items: list[dict[str, object]]) -> None:
    mock.post(_WIQL).mock(
        return_value=Response(
            200,
            json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": i["id"]} for i in items]},
        )
    )
    mock.get(_ITEMS).mock(return_value=Response(200, json={"value": items}))
    mock.get(_BIN).mock(return_value=Response(200, json={"count": 0, "value": []}))


# --- PG11: a failed state discovery is retried on the next call ------------------------------


@pytest.mark.asyncio
async def test_failed_state_discovery_is_retried_on_the_next_sync(cache: UnifiedCache) -> None:
    src = _azure(cache)
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
        states = mock.get(_STATES)
        states.side_effect = [Response(503), Response(503), Response(200, json=_TASK_STATES)]
        _mock_listing(mock, [_item("Closed")])
        await src.sync(since=None, identity=None)
        assert src._default_done_state is None
        await src.sync(since=None, identity=None)
    assert states.call_count == 3
    assert src._default_done_state == "Closed"


@pytest.mark.asyncio
async def test_successful_state_discovery_is_not_repeated(cache: UnifiedCache) -> None:
    src = _azure(cache)
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
        states = mock.get(_STATES).mock(return_value=Response(200, json=_TASK_STATES))
        _mock_listing(mock, [_item("Closed")])
        await src.sync(since=None, identity=None)
        await src.sync(since=None, identity=None)
    assert states.call_count == 1


# --- PG13: done_at comes from Azure and is not wiped ----------------------------------------


async def _sync_one(cache: UnifiedCache, item: dict[str, object]) -> dict[str, object]:
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
        mock.get(_STATES).mock(return_value=Response(200, json=_TASK_STATES))
        _mock_listing(mock, [item])
        await _azure(cache).sync(since=None, identity=None)
    rows = await cache.find_item_rows(source="azure", include_archived=True)
    return dict(rows[0])


@pytest.mark.asyncio
async def test_closed_work_item_maps_closed_date_to_done_at(cache: UnifiedCache) -> None:
    row = await _sync_one(
        cache, _item("Closed", **{"Microsoft.VSTS.Common.ClosedDate": "2026-06-03T10:00:00Z"})
    )
    assert row["done"] == 1
    assert str(row["done_at"]).startswith("2026-06-03T10:00:00")


@pytest.mark.asyncio
async def test_done_without_closed_date_falls_back_to_state_change_date(
    cache: UnifiedCache,
) -> None:
    row = await _sync_one(
        cache,
        _item("Closed", **{"Microsoft.VSTS.Common.StateChangeDate": "2026-06-04T09:00:00Z"}),
    )
    assert str(row["done_at"]).startswith("2026-06-04T09:00:00")


@pytest.mark.asyncio
async def test_resync_of_a_done_item_keeps_its_done_at(cache: UnifiedCache) -> None:
    await _sync_one(
        cache, _item("Closed", **{"Microsoft.VSTS.Common.ClosedDate": "2026-06-03T10:00:00Z"})
    )
    row = await _sync_one(cache, _item("Closed"))
    assert str(row["done_at"]).startswith("2026-06-03T10:00:00")


@pytest.mark.asyncio
async def test_open_work_item_has_no_done_at(cache: UnifiedCache) -> None:
    await _sync_one(
        cache, _item("Closed", **{"Microsoft.VSTS.Common.ClosedDate": "2026-06-03T10:00:00Z"})
    )
    row = await _sync_one(cache, _item("Active"))
    assert row["done"] == 0
    assert row["done_at"] is None


# --- PG20: import_remote flags assignment with the configured identity ----------------------


async def _import(cache: UnifiedCache, upn: str) -> dict[str, object]:
    src = _azure(cache, upn=upn)
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
        mock.get(_STATES).mock(return_value=Response(200, json=_TASK_STATES))
        mock.get(_ITEMS).mock(return_value=Response(200, json={"value": [_item("Active")]}))
        item_id = await src.import_remote("42")
    row = await cache.get_item_row(item_id)
    assert row is not None
    return dict(row)


@pytest.mark.asyncio
async def test_import_remote_marks_an_item_assigned_to_me(cache: UnifiedCache) -> None:
    row = await _import(cache, "USER@example.com")
    assert row["assigned_to_me"] == 1


@pytest.mark.asyncio
async def test_import_remote_leaves_someone_elses_item_unassigned(cache: UnifiedCache) -> None:
    row = await _import(cache, "other@example.com")
    assert row["assigned_to_me"] == 0


# --- PG26: a capped listing that skips pruning is visible in the status --------------------


async def _sync_with(src: AzureSource, items: list[dict[str, object]]) -> None:
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
        mock.get(_STATES).mock(return_value=Response(200, json=_TASK_STATES))
        _mock_listing(mock, items)
        await src.sync(since=None, identity=None)


@pytest.mark.asyncio
async def test_capped_listing_reports_a_prune_skipped_warning(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(azure_module, "_WIQL_LISTING_CAP", 1)
    src = _azure(cache)
    await _sync_with(src, [_item("Active")])
    status = src.sync_state()
    assert status.last_error is None
    assert any("deleted work items were not removed" in w for w in status.warnings)


@pytest.mark.asyncio
async def test_warning_clears_once_a_listing_fits(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _azure(cache)
    monkeypatch.setattr(azure_module, "_WIQL_LISTING_CAP", 1)
    await _sync_with(src, [_item("Active")])
    monkeypatch.setattr(azure_module, "_WIQL_LISTING_CAP", 20_000)
    await _sync_with(src, [_item("Active")])
    assert src.sync_state().warnings == ()


# --- PERF-203: deletions come from the recycle bin between full listings ---------------------


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _azure_at(cache: UnifiedCache, clock: _Clock) -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    return AzureSource(source_context(cache, "azure", settings, clock=clock))


async def _run(
    src: AzureSource, items: list[dict[str, object]], binned: list[int] | None
) -> tuple[int, int]:
    """One complete sync; returns (WIQL calls, recycle bin calls)."""
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get(_FIELDS).mock(return_value=Response(200, json={"value": []}))
        mock.get(_STATES).mock(return_value=Response(200, json=_TASK_STATES))
        _mock_listing(mock, items)
        # The same pattern is the same route in respx: this answer replaces the empty bin.
        bin_route = mock.get(_BIN).mock(
            return_value=Response(403, json={"message": "no access"})
            if binned is None
            else Response(200, json={"count": len(binned), "value": [{"id": i} for i in binned]})
        )
        await src.sync(since=None, identity=None)
        assert src.sync_state().last_error is None
        return _wiql_calls(mock), bin_route.call_count


def _wiql_calls(mock: respx.MockRouter) -> int:
    return sum(1 for call in mock.calls if call.request.url.path == _WIQL)


async def _cached_ids(cache: UnifiedCache) -> set[str]:
    return {str(r["external_id"]) for r in await cache.find_item_rows(source="azure")}


@pytest.mark.asyncio
async def test_between_full_listings_only_the_recycle_bin_is_read(cache: UnifiedCache) -> None:
    clock = _Clock()
    src = _azure_at(cache, clock)
    first, second = _item("Active"), _item("Active", **{"System.Title": "Second"})
    second["id"] = 2
    assert await _run(src, [first, second], []) == (2, 0)  # the first run lists the project
    clock.now += timedelta(minutes=5)
    assert await _run(src, [first], [2]) == (1, 1)  # the changes query, then the bin
    assert await _cached_ids(cache) == {str(first["id"])}


@pytest.mark.asyncio
async def test_an_unreadable_recycle_bin_falls_back_to_the_full_listing(
    cache: UnifiedCache,
) -> None:
    clock = _Clock()
    src = _azure_at(cache, clock)
    first, second = _item("Active"), _item("Active")
    second["id"] = 2
    await _run(src, [first, second], [])
    clock.now += timedelta(minutes=5)
    assert await _run(src, [first], None) == (2, 1)
    assert await _cached_ids(cache) == {str(first["id"])}


@pytest.mark.asyncio
async def test_a_full_listing_every_few_hours_finds_items_purged_from_the_bin(
    cache: UnifiedCache,
) -> None:
    clock = _Clock()
    src = _azure_at(cache, clock)
    first, second = _item("Active"), _item("Active")
    second["id"] = 2
    await _run(src, [first, second], [])
    clock.now += timedelta(hours=1)
    assert await _run(src, [first], []) == (1, 1)  # purged from the bin: not seen yet
    assert await _cached_ids(cache) == {str(first["id"]), "2"}
    clock.now += timedelta(hours=6)
    assert await _run(src, [first], []) == (2, 0)
    assert await _cached_ids(cache) == {str(first["id"])}
