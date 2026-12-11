from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.sources.notion.source import NotionSource, _relation_prop, _relation_refs
from tests.databases import make_cache
from tests.providers._context import source_context

_SCHEMA = {
    "properties": {
        "Name": {"type": "title"},
        "Parent item": {"type": "relation"},
        "Blocked by": {"type": "relation"},
        "Blocking": {"type": "relation"},
    }
}


def _page(page_id: str, **relations: list[str]) -> dict[str, object]:
    props: dict[str, object] = {"Name": {"type": "title", "title": [{"plain_text": page_id}]}}
    for name, ids in relations.items():
        props[name.replace("_", " ")] = {"type": "relation", "relation": [{"id": i} for i in ids]}
    return {
        "object": "page",
        "id": page_id,
        "url": f"https://www.notion.so/{page_id}",
        "created_time": "2026-06-01T00:00:00.000Z",
        "last_edited_time": "2026-06-02T00:00:00.000Z",
        "archived": False,
        "properties": props,
    }


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _sync(
    cache: UnifiedCache,
    pages: list[dict[str, object]],
    schema: dict[str, object] = _SCHEMA,
    settings: Settings | None = None,
):
    settings = settings or Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(return_value=Response(200, json=schema))
        mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(200, json={"results": pages, "has_more": False})
        )
        return await src.sync(since=None, identity=None)


async def _id(cache: UnifiedCache, page_id: str) -> str:
    row = await cache.get_item_by_external(source="notion", external_id=page_id)
    assert row is not None
    return str(row["id"])


def test_relation_prop_uses_conventional_name_only_if_it_is_a_relation() -> None:
    assert _relation_prop(_SCHEMA["properties"], None, "Parent item") == "Parent item"  # type: ignore[arg-type]
    assert _relation_prop({"Parent item": {"type": "rich_text"}}, None, "Parent item") is None


def test_relation_prop_configured_name_must_exist() -> None:
    with pytest.raises(ConfigError):
        _relation_prop(_SCHEMA["properties"], "Epic", "Parent item")  # type: ignore[arg-type]


def test_relation_refs_none_when_property_absent() -> None:
    assert _relation_refs({}, None) is None
    refs = _relation_refs({"Blocked by": {"relation": [{"id": "a-b"}]}}, "Blocked by")
    assert refs is not None and {r.external_id for r in refs} == {"a-b"}


async def test_sub_items_and_dependencies_sync(cache: UnifiedCache) -> None:
    result = await _sync(
        cache,
        [
            _page("epic"),
            _page("task", Parent_item=["epic"], Blocked_by=["blocker"]),
            _page("blocker", Blocking=["task"]),
        ],
    )
    assert result.outcome == "ok", result.error
    epic = await _id(cache, "epic")
    task = await _id(cache, "task")
    blocker = await _id(cache, "blocker")
    row = await cache.get_item_row(task)
    assert row is not None and row["parent_item_id"] == epic
    assert await cache.list_blockers(item_id=task) == [blocker]


async def test_unsynced_relation_target_becomes_placeholder(cache: UnifiedCache) -> None:
    await _sync(cache, [_page("task", Parent_item=["other-team-epic"])])
    ghost = await cache.get_item_by_external(source="notion", external_id="other-team-epic")
    assert ghost is not None and ghost["is_placeholder"] == 1
    assert ghost["external_url"] == "https://www.notion.so/otherteamepic"


async def test_database_without_parent_property_keeps_hand_set_parent(cache: UnifiedCache) -> None:
    schema = {"properties": {"Name": {"type": "title"}}}
    await _sync(cache, [_page("a"), _page("b")], schema=schema)
    a, b = await _id(cache, "a"), await _id(cache, "b")
    await cache.set_item_parent(item_id=b, parent_id=a)
    await _sync(cache, [_page("a"), _page("b")], schema=schema)
    row = await cache.get_item_row(b)
    assert row is not None and row["parent_item_id"] == a


async def test_configured_property_name_is_honoured(cache: UnifiedCache) -> None:
    settings = Settings()
    settings.notion_parent_property = "Epic"
    schema = {"properties": {"Name": {"type": "title"}, "Epic": {"type": "relation"}}}
    page = _page("child")
    page["properties"]["Epic"] = {"type": "relation", "relation": [{"id": "boss"}]}  # type: ignore[index]
    await _sync(cache, [page], schema=schema, settings=settings)
    child, boss = await _id(cache, "child"), await _id(cache, "boss")
    row = await cache.get_item_row(child)
    assert row is not None and row["parent_item_id"] == boss
