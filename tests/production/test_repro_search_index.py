"""Reproductions for production-deployment-plan P26 (index the fields people search by),
P27 (one query syntax everywhere) and P30 (ranking)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.search_query import parse_search_query
from tests.databases import make_cache

HEADERS = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
async def cache():
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _item(cache: UnifiedCache, id: str, title: str, **kw: object) -> None:
    kw.setdefault("source", "local")
    kw.setdefault("external_id", None)
    await cache.upsert_item(id=id, title=title, **kw)  # type: ignore[arg-type]


async def _ids(cache: UnifiedCache, text: str, **kw: object) -> list[str]:
    return [r["id"] for r in await cache.search_item_rows(text, limit=20, **kw)]  # type: ignore[arg-type]


# ----------------------------------------------------------------------------- P26


async def test_p26_external_ids_are_searchable(cache: UnifiedCache) -> None:
    await _item(cache, "az", "Fix login", source="azure", external_id="1117")
    await _item(cache, "gh", "Retry sync", source="github", external_id="acme/web#501")
    await _item(cache, "other", "Unrelated")
    assert await _ids(cache, "1117") == ["az"]
    assert await _ids(cache, "#501") == ["gh"]
    assert await _ids(cache, "acme/web#501") == ["gh"]


async def test_p26_tags_and_project_names_are_searchable(cache: UnifiedCache) -> None:
    await cache.upsert_project(id="p1", source="local", external_id=None, name="Billing overhaul")
    await _item(cache, "a", "Write invoice template", project_id="p1")
    await _item(cache, "b", "Plain note")
    await cache.upsert_tag(id="t1", name="urgent")
    await cache.add_item_tag(item_id="b", tag_id="t1")
    assert await _ids(cache, "billing") == ["a"]
    assert await _ids(cache, "urgent") == ["b"]


async def test_p26_index_follows_tag_removal_and_project_rename(cache: UnifiedCache) -> None:
    await cache.upsert_project(id="p1", source="local", external_id=None, name="Alpha")
    await _item(cache, "a", "Thing", project_id="p1")
    await cache.upsert_tag(id="t1", name="urgent")
    await cache.add_item_tag(item_id="a", tag_id="t1")
    assert await _ids(cache, "alpha") == ["a"] and await _ids(cache, "urgent") == ["a"]
    await cache.remove_item_tag(item_id="a", tag_id="t1")
    await cache.upsert_project(id="p1", source="local", external_id=None, name="Omega")
    assert await _ids(cache, "urgent") == []
    assert await _ids(cache, "alpha") == [] and await _ids(cache, "omega") == ["a"]


async def test_p26_assignee_state_and_type_from_provider_metadata(cache: UnifiedCache) -> None:
    meta = {
        "state": "Active",
        "work_item_type": "Bug",
        "assignee": {"displayName": "Dana Whitfield", "uniqueName": "dana@example.com"},
    }
    await _item(
        cache, "az", "Crash on save", source="azure", external_id="9", raw_payload=json.dumps(meta)
    )
    await _item(cache, "x", "Other")
    assert await _ids(cache, "whitfield") == ["az"]
    assert await _ids(cache, "bug") == ["az"]
    assert await _ids(cache, "dana@example.com") == ["az"]


async def test_p26_fts_status_covers_the_new_index(cache: UnifiedCache) -> None:
    await _item(cache, "a", "one")
    await _item(cache, "b", "two")
    status = await cache.get_fts_status()
    assert (status.items, status.indexed, status.in_sync) == (2, 2, True)
    await cache.rebuild_fts()
    assert (await cache.get_fts_status()).in_sync


# ----------------------------------------------------------------------------- P30


async def test_p30_exact_id_and_exact_title_come_first(cache: UnifiedCache) -> None:
    await _item(
        cache, "mentions", "Discuss ticket 1117 in the standup notes " * 3, body="1117 1117"
    )
    await _item(cache, "exact_id", "Real work", source="azure", external_id="1117")
    await _item(cache, "exact_title", "1117")
    ranked = await _ids(cache, "1117")
    assert ranked[0] in {"exact_id", "exact_title"} and set(ranked) == {
        "mentions",
        "exact_id",
        "exact_title",
    }
    assert ranked.index("mentions") == 2


async def test_p30_stemming_finds_related_word_forms(cache: UnifiedCache) -> None:
    await _item(cache, "a", "Run the migration checks")
    assert await _ids(cache, "running") == ["a"]
    assert await _ids(cache, "checked") == ["a"]


async def test_p30_open_and_recent_items_outrank_done_and_stale_ones(cache: UnifiedCache) -> None:
    old = datetime.now(UTC) - timedelta(days=400)
    await _item(cache, "done_old", "deploy checklist", is_task=True, done=True, updated_at=old)
    await _item(cache, "open_new", "deploy checklist", is_task=True)
    assert await _ids(cache, "deploy checklist") == ["open_new", "done_old"]


async def test_p30_title_only_matches_still_show_a_snippet(cache: UnifiedCache) -> None:
    await _item(cache, "a", "Quarterly roadmap", body="")
    ((row, snippet),) = await cache.search_items_with_snippets("roadmap", limit=5)
    assert row["id"] == "a"
    assert "roadmap" in snippet.lower()


# ----------------------------------------------------------------------------- P27


def test_p27_parser_extracts_filters_and_leaves_free_text() -> None:
    q = parse_search_query(
        'source:github project:"Billing overhaul" #urgent is:open assignee:me type:Bug '
        "due:overdue state:Active login page"
    )
    assert q.text == "login page"
    assert q.source == "github"
    assert q.project == "Billing overhaul"
    assert q.tags == ("urgent",)
    assert q.flags == frozenset({"open"})
    assert q.assignee == "me" and q.type == "Bug" and q.due == "overdue" and q.state == "Active"


def test_p27_unknown_prefixes_and_plain_hashes_stay_text() -> None:
    q = parse_search_query("note:something C#sharp #  ")
    assert q.text == "note:something C#sharp #"
    assert q.tags == ()


def test_p27_multiple_flags_and_tags() -> None:
    q = parse_search_query("is:blocked is:task #a #b")
    assert q.flags == frozenset({"blocked", "task"}) and q.tags == ("a", "b") and q.text == ""


@pytest.mark.parametrize("bad", ["is:nonsense", "due:someday"])
def test_p27_invalid_values_are_reported_not_ignored(bad: str) -> None:
    from notesmcp.core.errors import ValidationError

    with pytest.raises(ValidationError):
        parse_search_query(bad)


def _seed(client: TestClient) -> dict[str, str]:
    ids = {}
    for title, extra in (
        ("login page task", {"is_task": True, "tags": ["urgent"]}),
        ("login page done", {"is_task": True}),
        ("login note", {}),
    ):
        ids[title] = client.post(
            "/api/v1/items", json={"title": title, **extra}, headers=HEADERS
        ).json()["id"]
    client.patch(f"/api/v1/items/{ids['login page done']}", json={"done": True}, headers=HEADERS)
    return ids


def test_p27_same_query_same_results_in_mcp_search_console_and_palette(client: TestClient) -> None:
    ids = _seed(client)
    query = "login is:open #urgent"
    api = client.get(
        f"/api/v1/queries/find-items?q={query.replace(' ', '%20').replace('#', '%23')}",
        headers=HEADERS,
    ).json()
    api_ids = {i["id"] for i in api["items"]}
    assert api_ids == {ids["login page task"]}

    page = client.get("/search", params={"q": query}).text
    assert 'value="login is:open #urgent"' in page

    palette = client.get("/api/ui/palette", params={"q": query}).json()["items"]
    titles = {i["label"] for i in palette if i["kind"] == "item"}
    assert titles == {"login page task"}


def test_p27_filter_only_query_lists_matches(client: TestClient) -> None:
    ids = _seed(client)
    r = client.get("/api/v1/queries/find-items?q=is:done", headers=HEADERS).json()
    assert {i["id"] for i in r["items"]} == {ids["login page done"]}


def test_p27_console_scope_spellings_are_part_of_the_same_syntax() -> None:
    q = parse_search_query("is:doing is:stale done:no assigned:me report")
    assert q.flags == frozenset({"doing", "stale", "open"})
    assert q.assignee == "me" and q.text == "report"


def test_p27_scope_filters_work_inside_search(client: TestClient) -> None:
    ids = {}
    for title, extra in (
        ("doing alpha", {"is_task": True, "tags": ["doing"]}),
        ("plain alpha", {}),
    ):
        ids[title] = client.post(
            "/api/v1/items", json={"title": title, **extra}, headers=HEADERS
        ).json()["id"]
    found = client.get("/api/v1/queries/find-items?q=alpha%20is:doing", headers=HEADERS).json()[
        "items"
    ]
    assert [i["id"] for i in found] == [ids["doing alpha"]]
    stale = client.get("/api/v1/queries/find-items?q=alpha%20is:stale", headers=HEADERS).json()[
        "items"
    ]
    assert stale == []  # both were just created
