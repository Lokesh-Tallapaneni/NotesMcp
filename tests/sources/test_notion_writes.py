"""Remote write-through tests for NotionSource."""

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
from notesmcp.sources.notion.source import NotionSource
from tests.databases import make_cache
from tests.providers._context import source_context

_PAGE_ID = "1a2b3c-page"


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> NotionSource:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    settings.timezone = "Europe/Berlin"
    return NotionSource(source_context(cache, "notion", settings))


def _ok_db_probe(mock: respx.MockRouter) -> None:
    schema = {"Name": {"type": "title"}, "Done": {"type": "checkbox"}}
    mock.get("/v1/databases/db-123").mock(return_value=Response(200, json={"properties": schema}))


@pytest.mark.asyncio
async def test_mark_done_patches_done_true(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.mark_done(external_id=_PAGE_ID, external_url=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["properties"]["Done"]["checkbox"] is True


@pytest.mark.asyncio
async def test_mark_undone_patches_done_false(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.mark_undone(external_id=_PAGE_ID, external_url=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["properties"]["Done"]["checkbox"] is False


@pytest.mark.asyncio
async def test_set_body_updates_body_rich_text(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_body(external_id=_PAGE_ID, external_url=None, body="hello world")
    body = json.loads(route.calls.last.request.content.decode())
    runs = body["properties"]["Body"]["rich_text"]
    assert runs[0]["text"]["content"] == "hello world"


@pytest.mark.asyncio
async def test_set_due_sets_date_property(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    when = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_due(external_id=_PAGE_ID, external_url=None, due_at=when)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["properties"]["Due"]["date"]["start"].startswith("2026-07-01")


@pytest.mark.asyncio
async def test_set_due_none_clears_date_property(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_due(external_id=_PAGE_ID, external_url=None, due_at=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["properties"]["Due"]["date"] is None


@pytest.mark.asyncio
async def test_http_400_raises_adapter_error(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(400, json={}))
        with pytest.raises(AdapterError) as ei:
            await src.mark_done(external_id=_PAGE_ID, external_url=None)
    assert ei.value.backend == "notion"


@pytest.mark.asyncio
async def test_set_body_400_hints_missing_body_property(cache: UnifiedCache) -> None:
    """A 400 validation_error on set_body surfaces a hint about the schema."""
    src = _make_source(cache)
    notion_error = {
        "object": "error",
        "status": 400,
        "code": "validation_error",
        "message": "Body is not a property that exists.",
    }
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(400, json=notion_error))
        with pytest.raises(AdapterError) as ei:
            await src.set_body(external_id=_PAGE_ID, external_url=None, body="hi")
    assert ei.value.backend == "notion"
    msg = str(ei.value)
    assert "Body" in msg
    assert "missing" in msg.lower() or "add it" in msg.lower()


@pytest.mark.asyncio
async def test_set_body_uses_discovered_rich_text_property_name(cache: UnifiedCache) -> None:
    """Bug 7: writes target whatever rich_text property the database has."""
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        # Database schema names the rich_text property "Description", not "Body".
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(
                200,
                json={
                    "properties": {
                        "Name": {"type": "title"},
                        "Description": {"type": "rich_text"},
                        "Complete": {"type": "checkbox"},
                        "Deadline": {"type": "date"},
                    }
                },
            )
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_body(external_id=_PAGE_ID, external_url=None, body="hello world")
    body = json.loads(route.calls.last.request.content.decode())
    assert "Description" in body["properties"]
    assert "Body" not in body["properties"]


@pytest.mark.asyncio
async def test_mark_done_uses_discovered_checkbox_property_name(cache: UnifiedCache) -> None:
    """Bug 7: mark_done writes to the first checkbox property of the schema."""
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(
                200,
                json={
                    "properties": {
                        "Name": {"type": "title"},
                        "Complete": {"type": "checkbox"},
                    }
                },
            )
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.mark_done(external_id=_PAGE_ID, external_url=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["properties"]["Complete"]["checkbox"] is True


@pytest.mark.asyncio
async def test_set_body_prefers_property_named_Body_when_present(cache: UnifiedCache) -> None:
    """Discovery prefers the conventional 'Body' name over any other rich_text column."""
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        # Notes appears before Body in iteration order; discovery must still
        # pick Body because it is the conventional name.
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(
                200,
                json={
                    "properties": {
                        "Name": {"type": "title"},
                        "Notes": {"type": "rich_text"},
                        "Body": {"type": "rich_text"},
                    }
                },
            )
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_body(external_id=_PAGE_ID, external_url=None, body="hello world")
    body = json.loads(route.calls.last.request.content.decode())
    assert "Body" in body["properties"]
    assert "Notes" not in body["properties"]


@pytest.mark.asyncio
async def test_set_due_uses_discovered_date_property_name(cache: UnifiedCache) -> None:
    """Bug 7: set_due writes to the first date property of the schema."""
    src = _make_source(cache)
    when = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    with respx.mock(base_url="https://api.notion.com") as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(
                200,
                json={
                    "properties": {
                        "Name": {"type": "title"},
                        "Deadline": {"type": "date"},
                    }
                },
            )
        )
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_due(external_id=_PAGE_ID, external_url=None, due_at=when)
    body = json.loads(route.calls.last.request.content.decode())
    assert "Deadline" in body["properties"]


@pytest.mark.parametrize(
    ("when", "start"),
    [
        (datetime(2026, 7, 5, 22, 0, tzinfo=UTC), "2026-07-06"),
        (datetime(2026, 7, 6, 7, 30, tzinfo=UTC), "2026-07-06T07:30:00+00:00"),
    ],
)
async def test_a_day_due_is_written_as_a_date(
    cache: UnifiedCache, when: datetime, start: str
) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_due(external_id=_PAGE_ID, external_url=None, due_at=when)
    assert json.loads(route.calls.last.request.content)["properties"]["Due"]["date"] == {
        "start": start
    }


async def test_a_validation_error_that_does_not_name_the_property_keeps_notions_words(
    cache: UnifiedCache,
) -> None:
    src = _make_source(cache)
    too_long = {
        "code": "validation_error",
        "message": "body.properties.Body.rich_text[0] is too long.",
    }
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(400, json=too_long))
        with pytest.raises(AdapterError, match="is too long") as ei:
            await src.set_body(external_id=_PAGE_ID, external_url=None, body="hi")
    assert "missing" not in str(ei.value)


async def test_a_long_body_is_split_into_2000_character_pieces(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.notion.com") as mock:
        _ok_db_probe(mock)
        route = mock.patch(f"/v1/pages/{_PAGE_ID}").mock(return_value=Response(200, json={}))
        await src.set_body(external_id=_PAGE_ID, external_url=None, body="x" * 4500)
    sent = json.loads(route.calls.last.request.content)["properties"]["Body"]["rich_text"]
    assert [len(r["text"]["content"]) for r in sent] == [2000, 2000, 500]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("6f1c2d3e-0000-4000-8000-00000000abcd", True),
        ("6f1c2d3e00004000800000000000abcd", True),
        ("6F1C2D3E-0000-4000-8000-00000000ABCD", True),
        ("someone-else", False),
    ],
)
def test_a_notion_user_id_matches_with_or_without_dashes(
    cache: UnifiedCache, value: str, expected: bool
) -> None:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    settings.notion_user_id = "6f1c2d3e-0000-4000-8000-00000000abcd"
    assert (
        NotionSource(source_context(cache, "notion", settings)).identity_matches(value) is expected
    )
