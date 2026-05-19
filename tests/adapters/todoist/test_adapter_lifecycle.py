"""Lifecycle and protocol-shape tests for TodoistAdapter."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from notesmcp.adapters.todoist import TodoistAdapter
from notesmcp.core.ports import StorageAdapter

pytestmark = pytest.mark.asyncio

_PROBE_RESPONSE = {
    "sync_token": "abc",
    "full_sync": True,
    "items": [],
    "projects": [],
    "labels": [],
    "sections": [],
    "temp_id_mapping": {},
    "sync_status": {},
}


async def test_adapter_open_close_runs_migrations(tmp_path: Path) -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/sync/v9/sync", name="probe").mock(
            return_value=httpx.Response(200, json=_PROBE_RESPONSE)
        )
        ad = TodoistAdapter(token="t1", cache_path=tmp_path / "td.db")
        await ad.open()
        try:
            versions = await ad.schema_versions()
            assert versions == [1]
        finally:
            await ad.close()


async def test_adapter_idempotent_migrate(tmp_path: Path) -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/sync/v9/sync", name="probe").mock(
            return_value=httpx.Response(200, json=_PROBE_RESPONSE)
        )
        ad = TodoistAdapter(token="t1", cache_path=tmp_path / "td.db")
        await ad.open()
        try:
            await ad.migrate()
            await ad.migrate()
            assert await ad.schema_versions() == [1]
        finally:
            await ad.close()


async def test_adapter_satisfies_storage_protocol(adapter: TodoistAdapter) -> None:
    assert isinstance(adapter, StorageAdapter)


async def test_unimplemented_methods_raise(adapter: TodoistAdapter) -> None:
    with pytest.raises(NotImplementedError):
        await adapter.sync()
    with pytest.raises(NotImplementedError):
        await adapter.get_item("any")  # type: ignore[arg-type]
    with pytest.raises(NotImplementedError):
        await adapter.list_tags()
