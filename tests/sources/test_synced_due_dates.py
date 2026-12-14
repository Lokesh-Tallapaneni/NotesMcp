"""A sync keeps a Todoist or Azure due date, and clears it when upstream does."""

from __future__ import annotations

import json
from typing import Any

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.services.recurrence import remote_repeat
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_azure_source import _WORK_ITEM, _install_probe_mocks
from tests.sources.test_todoist_source import _TASK, _sync_response


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _todoist_sync(cache: UnifiedCache, due: object) -> str | None:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    src = TodoistSource(source_context(cache, "todoist", settings))
    task = {**_TASK, "due": due}
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([task])))
        await src.sync(since=None, identity="user-uuid-1")
    (row,) = await cache.find_item_rows(source="todoist")
    return row["due_at"]


@pytest.mark.parametrize(
    ("due", "expected_prefix"),
    [
        ({"date": "2026-07-01T09:30:00Z", "string": "Jul 1"}, "2026-07-01T09:30:00"),
        ({"date": "2026-07-01", "string": "Jul 1"}, "2026-07-01T00:00:00"),
        ({"date": "2026-07-01T09:30:00", "string": "Jul 1 9:30"}, "2026-07-01T09:30:00"),
    ],
)
async def test_a_todoist_sync_keeps_the_due_date(
    cache: UnifiedCache, due: dict[str, str], expected_prefix: str
) -> None:
    stored = await _todoist_sync(cache, due)
    assert stored is not None and stored.startswith(expected_prefix)


@pytest.mark.parametrize("due", [None, {}, {"string": "someday"}])
async def test_a_todoist_task_without_a_due_date_has_none(cache: UnifiedCache, due: object) -> None:
    assert await _todoist_sync(cache, due) is None


async def test_a_second_todoist_sync_does_not_erase_the_date(cache: UnifiedCache) -> None:
    due = {"date": "2026-07-01T09:30:00Z", "string": "Jul 1"}
    first = await _todoist_sync(cache, due)
    second = await _todoist_sync(cache, due)
    assert first == second is not None


async def test_clearing_the_due_date_upstream_clears_it_here(cache: UnifiedCache) -> None:
    await _todoist_sync(cache, {"date": "2026-07-01T09:30:00Z", "string": "Jul 1"})
    assert await _todoist_sync(cache, None) is None


async def _todoist_repeat_after_sync(cache: UnifiedCache, due: object) -> dict[str, Any] | None:
    await _todoist_sync(cache, due)
    (row,) = await cache.find_item_rows(source="todoist")
    return remote_repeat("todoist", json.loads(row["raw_payload"] or "{}"))


async def test_a_todoist_repeat_is_still_shown_after_a_sync(cache: UnifiedCache) -> None:
    due = {"date": "2026-07-01", "string": "every week", "is_recurring": True}
    repeat = await _todoist_repeat_after_sync(cache, due)
    assert repeat == {"rule": None, "label": "every week", "managed_by": "todoist"}


async def test_a_one_off_todoist_date_shows_no_repeat_after_a_sync(cache: UnifiedCache) -> None:
    due = {"date": "2026-07-01", "string": "Jul 1", "is_recurring": False}
    assert await _todoist_repeat_after_sync(cache, due) is None


async def _azure_sync(cache: UnifiedCache, due: str | None) -> str | None:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    fields = dict(_WORK_ITEM["fields"])  # type: ignore[call-overload]
    if due is not None:
        fields["Microsoft.VSTS.Scheduling.DueDate"] = due
    item = {**_WORK_ITEM, "fields": fields}
    src = AzureSource(source_context(cache, "azure", settings))
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 42}]}
            )
        )
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(
            return_value=Response(200, json={"value": [item]})
        )
        await src.sync(since=None, identity=None)
    (row,) = await cache.find_item_rows(source="azure")
    return row["due_at"]


async def test_an_azure_sync_keeps_the_due_date(cache: UnifiedCache) -> None:
    stored = await _azure_sync(cache, "2026-07-01T00:00:00Z")
    assert stored is not None and stored.startswith("2026-07-01T00:00:00")
    assert await _azure_sync(cache, "2026-07-01T00:00:00Z") == stored


async def test_an_azure_work_item_without_a_due_date_has_none(cache: UnifiedCache) -> None:
    assert await _azure_sync(cache, None) is None
