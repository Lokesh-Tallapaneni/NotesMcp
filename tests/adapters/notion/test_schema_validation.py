"""Schema-validation tests for NotionAdapter._ensure_schema."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.core.errors import ConfigError

pytestmark = pytest.mark.asyncio


def _schema_with(project_type: str) -> dict[str, object]:
    return {
        "id": "db123",
        "properties": {
            "Name": {"id": "title", "type": "title", "title": {}},
            "Body": {"id": "b", "type": "rich_text", "rich_text": {}},
            "Done": {"id": "d", "type": "checkbox", "checkbox": {}},
            "Tags": {"id": "t", "type": "multi_select", "multi_select": {"options": []}},
            "Project": {"id": "p", "type": project_type, project_type: {}},
            "Due": {"id": "u", "type": "date", "date": {}},
        },
    }


async def test_open_raises_config_error_when_project_is_relation(tmp_path: Path) -> None:
    body = _schema_with("relation")
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db123").mock(return_value=httpx.Response(200, json=body))
        ad = NotionAdapter(token="t", database_id="db123", cache_path=tmp_path / "nt.db")
        with pytest.raises(ConfigError, match="Project"):
            await ad.open()
        await ad.close()


async def test_open_raises_config_error_when_tags_is_select(tmp_path: Path) -> None:
    body: dict[str, object] = {
        "id": "db123",
        "properties": {
            "Name": {"id": "title", "type": "title", "title": {}},
            "Body": {"id": "b", "type": "rich_text", "rich_text": {}},
            "Done": {"id": "d", "type": "checkbox", "checkbox": {}},
            "Tags": {"id": "t", "type": "select", "select": {"options": []}},
            "Project": {"id": "p", "type": "select", "select": {"options": []}},
            "Due": {"id": "u", "type": "date", "date": {}},
        },
    }
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db123").mock(return_value=httpx.Response(200, json=body))
        ad = NotionAdapter(token="t", database_id="db123", cache_path=tmp_path / "nt.db")
        with pytest.raises(ConfigError, match="Tags"):
            await ad.open()
        await ad.close()


async def test_open_succeeds_when_all_properties_have_correct_types(tmp_path: Path) -> None:
    body = _schema_with("select")
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db123").mock(return_value=httpx.Response(200, json=body))
        ad = NotionAdapter(token="t", database_id="db123", cache_path=tmp_path / "nt.db")
        await ad.open()
        try:
            assert ad._title_prop == "Name"
        finally:
            await ad.close()
