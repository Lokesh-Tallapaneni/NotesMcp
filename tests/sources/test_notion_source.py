from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.providers.contract import SyncResult
from notesmcp.sources.notion.source import NotionSource
from tests.databases import make_cache
from tests.providers._context import source_context

# Notion page shape mirrors what /v1/databases/{id}/query returns. Property
# names follow the legacy Notion adapter: title is dynamic (default "Name"),
# Body/Done/Due are conventional. "Assignee" (people-typed) is detected at
# runtime — any people-typed property may carry the identity.
_PAGE: dict[str, object] = {
    "object": "page",
    "id": "1a2b3c-page",
    "url": "https://www.notion.so/Hello-1a2b3c",
    "created_time": "2026-06-01T00:00:00.000Z",
    "last_edited_time": "2026-06-02T00:00:00.000Z",
    "archived": False,
    "properties": {
        "Name": {
            "type": "title",
            "title": [{"plain_text": "Hello"}],
        },
        "Body": {
            "type": "rich_text",
            "rich_text": [{"plain_text": "World"}],
        },
        "Done": {"type": "checkbox", "checkbox": False},
        "Due": {"type": "date", "date": None},
        "Assignee": {
            "type": "people",
            "people": [{"id": "notion-user-uuid-1"}],
        },
    },
}


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_notion_sync_upserts_assigned_to_me(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(200, json={"results": [_PAGE], "has_more": False})
        )
        result = await src.sync(since=None, identity="notion-user-uuid-1")
    assert isinstance(result, SyncResult)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    rows = await cache.find_item_rows(source="notion")
    assert len(rows) == 1
    assert rows[0]["external_id"] == "1a2b3c-page"
    assert rows[0]["assigned_to_me"] == 1
    assert rows[0]["external_url"] == _PAGE["url"]
    assert rows[0]["title"] == "Hello"
    assert rows[0]["body"] == "World"


@pytest.mark.asyncio
async def test_notion_sync_not_assigned_marks_zero(cache: UnifiedCache) -> None:
    page = {
        **_PAGE,
        "properties": {
            **_PAGE["properties"],  # type: ignore[dict-item]
            "Assignee": {
                "type": "people",
                "people": [{"id": "someone-else-uuid"}],
            },
        },
    }
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(200, json={"results": [page], "has_more": False})
        )
        result = await src.sync(since=None, identity="notion-user-uuid-1")
    assert result.outcome == "ok"
    rows = await cache.find_item_rows(source="notion")
    assert len(rows) == 1
    assert rows[0]["assigned_to_me"] == 0


@pytest.mark.asyncio
async def test_notion_sync_emits_database_project_with_title(cache: UnifiedCache) -> None:
    """One project row per Notion database, named after the database title."""
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(
                200,
                json={
                    "properties": {"Name": {"type": "title"}},
                    "title": [{"plain_text": "Engineering Tasks"}],
                },
            )
        )
        mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(200, json={"results": [_PAGE], "has_more": False})
        )
        await src.sync(since=None, identity="notion-user-uuid-1")
    projects = await cache.list_project_rows(source="notion")
    assert len(projects) == 1
    assert projects[0]["external_id"] == "db-123"
    assert projects[0]["name"] == "Engineering Tasks"
    rows = await cache.find_item_rows(source="notion")
    assert rows[0]["project_id"] == projects[0]["id"]


@pytest.mark.asyncio
async def test_notion_sync_falls_back_to_db_id_when_title_missing(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(200, json={"results": [_PAGE], "has_more": False})
        )
        await src.sync(since=None, identity="notion-user-uuid-1")
    projects = await cache.list_project_rows(source="notion")
    assert projects[0]["name"] == "db-123"


async def test_a_context_without_notion_settings_is_refused(cache: UnifiedCache) -> None:
    import dataclasses

    from notesmcp.core.errors import ConfigError

    ctx = source_context(cache, "notion", Settings(notion_token="t", notion_database_id="d"))
    bare = dataclasses.replace(ctx, settings=dataclasses.replace(ctx.settings, own=None))
    with pytest.raises(ConfigError, match="notion settings missing"):
        NotionSource(bare)


@pytest.mark.asyncio
async def test_a_synced_page_keeps_its_files(cache: UnifiedCache) -> None:
    """The sync stores the page's file properties, which the item view lists."""
    import json

    from notesmcp.sources._remote_attachments import remote_attachments

    page = {
        **_PAGE,
        "properties": {
            **_PAGE["properties"],  # type: ignore[dict-item]
            "Files": {
                "id": "f1",
                "type": "files",
                "files": [
                    {
                        "name": "brief.pdf",
                        "type": "file",
                        "file": {
                            "url": "https://files.notion.so/brief.pdf",
                            "expiry_time": "2099-01-01T00:00:00.000Z",
                        },
                    },
                    {"name": "ext.png", "type": "external", "external": {"url": "https://e/x.png"}},
                ],
            },
        },
    }
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(200, json={"results": [page], "has_more": False})
        )
        await src.sync(since=None, identity="notion-user-uuid-1")
    [row] = await cache.find_item_rows(source="notion")
    stored = json.loads(str(row["raw_payload"]))
    listed = remote_attachments("notion", stored)
    assert [a["name"] for a in listed] == ["brief.pdf", "ext.png"]
    # Notion's own file link expires within the hour; the page it sits on does not.
    assert [a["href"] for a in listed] == [_PAGE["url"], "https://e/x.png"]
    assert "files.notion.so" not in row["raw_payload"]
    # The body and other properties are not copied into the stored record.
    assert "World" not in row["raw_payload"] and "rich_text" not in row["raw_payload"]
