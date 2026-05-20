"""Lifecycle and protocol-shape tests for AzureDevOpsAdapter."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.ports import StorageAdapter

pytestmark = pytest.mark.asyncio

_STATES_BODY = {
    "count": 3,
    "value": [
        {"name": "To Do", "category": "Proposed"},
        {"name": "Doing", "category": "InProgress"},
        {"name": "Done", "category": "Completed"},
    ],
}


async def test_adapter_open_close_runs_migrations(tmp_path: Path) -> None:
    with respx.mock(base_url="https://dev.azure.com/myorg/myproj/_apis") as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(200, json={"value": []})
        )
        mock.get("/wit/workitemtypes/Task/states", name="states").mock(
            return_value=httpx.Response(200, json=_STATES_BODY)
        )
        ad = AzureDevOpsAdapter(
            org="myorg", project="myproj", token="pat", cache_path=tmp_path / "az.db"
        )
        await ad.open()
        try:
            versions = await ad.schema_versions()
            assert versions == [1]
        finally:
            await ad.close()


async def test_adapter_idempotent_migrate(tmp_path: Path) -> None:
    with respx.mock(base_url="https://dev.azure.com/myorg/myproj/_apis") as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(200, json={"value": []})
        )
        mock.get("/wit/workitemtypes/Task/states", name="states").mock(
            return_value=httpx.Response(200, json=_STATES_BODY)
        )
        ad = AzureDevOpsAdapter(
            org="myorg", project="myproj", token="pat", cache_path=tmp_path / "az.db"
        )
        await ad.open()
        try:
            await ad.migrate()
            await ad.migrate()
            assert await ad.schema_versions() == [1]
        finally:
            await ad.close()


async def test_adapter_satisfies_storage_protocol(adapter: AzureDevOpsAdapter) -> None:
    assert isinstance(adapter, StorageAdapter)


async def test_adapter_loads_states_on_open(adapter: AzureDevOpsAdapter) -> None:
    assert adapter._done_states == {"Done"}
    assert adapter._done_state == "Done"
    assert adapter._open_state == "To Do"
