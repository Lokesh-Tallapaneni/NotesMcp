"""Remote write-through tests for AzureSource."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context

_TASK_STATES = {
    "value": [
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


def _make_source(cache: UnifiedCache) -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    return AzureSource(source_context(cache, "azure", settings))


def _install_probe_mocks(mock: respx.MockRouter) -> None:
    mock.get("/orgX/projectY/_apis/wit/fields").mock(return_value=Response(200, json={"value": []}))
    mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
        return_value=Response(200, json=_TASK_STATES)
    )


@pytest.mark.asyncio
async def test_mark_done_patches_state_closed(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.mark_done(external_id="42", external_url=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert isinstance(body, list)
    assert body[0]["op"] == "add"
    assert body[0]["path"] == "/fields/System.State"
    assert body[0]["value"] == "Closed"
    # JSON Patch content-type carries the document semantically.
    assert route.calls.last.request.headers["content-type"] == "application/json-patch+json"


@pytest.mark.asyncio
async def test_set_due_patches_due_date(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    when = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.set_due(external_id="42", external_url=None, due_at=when)
    body = json.loads(route.calls.last.request.content.decode())
    assert body[0]["path"] == "/fields/Microsoft.VSTS.Scheduling.DueDate"
    assert body[0]["op"] == "add"
    assert body[0]["value"].startswith("2026-07-01")


@pytest.mark.asyncio
async def test_set_due_none_emits_remove_op(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.set_due(external_id="42", external_url=None, due_at=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert body[0]["op"] == "remove"
    assert "value" not in body[0]


@pytest.mark.asyncio
async def test_http_400_raises_adapter_error(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probe_mocks(mock)
        mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(return_value=Response(400))
        with pytest.raises(AdapterError) as ei:
            await src.mark_done(external_id="42", external_url=None)
    assert ei.value.backend == "azure"
