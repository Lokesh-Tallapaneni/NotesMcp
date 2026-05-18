"""Lifecycle and protocol-shape tests for GitHubAdapter."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.ids import ItemId
from notesmcp.core.ports import StorageAdapter

pytestmark = pytest.mark.asyncio


async def test_adapter_open_close_runs_migrations(tmp_path: Path) -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        ad = GitHubAdapter(
            token="ghp_x", owner="o", repo="r", cache_path=tmp_path / "gh.db"
        )
        await ad.open()
        try:
            versions = await ad.schema_versions()
            assert versions == [1]
        finally:
            await ad.close()


async def test_adapter_idempotent_migrate(tmp_path: Path) -> None:
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/o/r", name="probe").mock(
            return_value=httpx.Response(200, json={})
        )
        ad = GitHubAdapter(
            token="ghp_x", owner="o", repo="r", cache_path=tmp_path / "gh.db"
        )
        await ad.open()
        try:
            await ad.migrate()
            await ad.migrate()
            assert await ad.schema_versions() == [1]
        finally:
            await ad.close()


async def test_adapter_satisfies_storage_protocol(adapter: GitHubAdapter) -> None:
    assert isinstance(adapter, StorageAdapter)


async def test_unimplemented_methods_raise(adapter: GitHubAdapter) -> None:
    with pytest.raises(NotImplementedError):
        await adapter.sync()
    with pytest.raises(NotImplementedError):
        await adapter.get_item(ItemId("gh-issue-1"))
    with pytest.raises(NotImplementedError):
        await adapter.list_tags()
