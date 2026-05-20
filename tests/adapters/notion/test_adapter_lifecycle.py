"""Lifecycle and protocol-shape tests for NotionAdapter."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.ports import StorageAdapter

pytestmark = pytest.mark.asyncio

_SCHEMA_BODY = {
    "id": "db123",
    "properties": {
        "Name": {"id": "title", "type": "title", "title": {}},
        "Body": {"id": "b", "type": "rich_text", "rich_text": {}},
        "Done": {"id": "d", "type": "checkbox", "checkbox": {}},
        "Tags": {"id": "t", "type": "multi_select", "multi_select": {"options": []}},
        "Project": {"id": "p", "type": "select", "select": {"options": []}},
        "Due": {"id": "u", "type": "date", "date": {}},
    },
}


async def test_adapter_open_close_runs_migrations(tmp_path: Path) -> None:
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db123").mock(
            return_value=httpx.Response(200, json=_SCHEMA_BODY)
        )
        ad = NotionAdapter(
            token="t", database_id="db123", cache_path=tmp_path / "nt.db"
        )
        await ad.open()
        try:
            versions = await ad.schema_versions()
            assert versions == [1, 2]
        finally:
            await ad.close()


async def test_adapter_idempotent_migrate(tmp_path: Path) -> None:
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db123").mock(
            return_value=httpx.Response(200, json=_SCHEMA_BODY)
        )
        ad = NotionAdapter(
            token="t", database_id="db123", cache_path=tmp_path / "nt.db"
        )
        await ad.open()
        try:
            await ad.migrate()
            await ad.migrate()
            assert await ad.schema_versions() == [1, 2]
        finally:
            await ad.close()


async def test_adapter_satisfies_storage_protocol(adapter: NotionAdapter) -> None:
    assert isinstance(adapter, StorageAdapter)


async def test_open_discovers_title_property(adapter: NotionAdapter) -> None:
    assert adapter._title_prop == "Name"


async def test_open_discovers_custom_title_property(tmp_path: Path) -> None:
    schema_with_custom_title = {
        "id": "db123",
        "properties": {
            "Task": {"id": "title", "type": "title", "title": {}},
            "Body": {"id": "b", "type": "rich_text", "rich_text": {}},
            "Done": {"id": "d", "type": "checkbox", "checkbox": {}},
            "Tags": {"id": "t", "type": "multi_select", "multi_select": {"options": []}},
            "Project": {"id": "p", "type": "select", "select": {"options": []}},
            "Due": {"id": "u", "type": "date", "date": {}},
        },
    }
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db123").mock(
            return_value=httpx.Response(200, json=schema_with_custom_title)
        )
        ad = NotionAdapter(
            token="t", database_id="db123", cache_path=tmp_path / "nt.db"
        )
        await ad.open()
        try:
            assert ad._title_prop == "Task"
        finally:
            await ad.close()
