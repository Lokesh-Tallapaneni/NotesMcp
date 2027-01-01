"""``get_item`` reads by ids and by provider id; ``search_items`` reads by words.

Lists, lookups and text search are separate routes (``GET /queries/find-items``, ``GET /items``,
``GET /queries/search``), so none of their parameters share a schema.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlencode

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
FIND = "/api/v1/queries/find-items"
ITEMS = "/api/v1/items"
SEARCH = "/api/v1/queries/search"


def _add(client: TestClient, title: str, **extra: object) -> str:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": title, "is_task": True, **extra}, headers=H)
    return str(r.json()["id"])


def _find(client: TestClient, **params: object):  # noqa: F811
    return client.get(f"{FIND}?{urlencode(params, doseq=True)}", headers=H)


def _get(client: TestClient, **params: object):  # noqa: F811
    return client.get(f"{ITEMS}?{urlencode(params, doseq=True)}", headers=H)


def _search(client: TestClient, **params: object):  # noqa: F811
    return client.get(f"{SEARCH}?{urlencode(params, doseq=True)}", headers=H)


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("post", "/api/v1/queries/get-items"),
        ("post", "/api/v1/queries/find-by-external"),
    ],
)
def test_the_two_lookup_routes_are_gone(client: TestClient, method: str, url: str) -> None:  # noqa: F811
    _add(client, "Needle")
    kwargs = {"json": {}} if method == "post" else {"params": {"text": "Needle"}}
    r = getattr(client, method)(url, headers=H, **kwargs)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_ids_come_back_in_the_order_given_and_unknown_ids_are_skipped(client: TestClient) -> None:  # noqa: F811
    a, b = _add(client, "A"), _add(client, "B")
    body = _get(client, ids=[b, "01NOSUCHITEM000000000000", a]).json()
    assert [i["title"] for i in body["items"]] == ["B", "A"]
    assert set(body) == {"items"} and all("snippet" not in i for i in body["items"])


def test_ids_carry_pinned_and_honour_compact(client: TestClient) -> None:  # noqa: F811
    a = _add(client, "A", body="x" * 600)
    client.patch(f"/api/v1/items/{a}", json={"pinned": True}, headers=H)
    item = _get(client, ids=[a], compact="true").json()["items"][0]
    assert item["pinned"] is True and item["body_truncated"] is True


def test_more_than_100_ids_are_refused(client: TestClient) -> None:  # noqa: F811
    r = _get(client, ids=[f"id{i}" for i in range(101)])
    assert r.status_code == 422 and r.json()["details"]["field"] == "ids"


@pytest.mark.parametrize(
    ("params", "fields"),
    [
        ({"ids": ["x"], "external_id": "1", "source": "local"}, ["ids", "external_id"]),
        ({"ids": ["x"], "item_id": "x"}, ["ids", "item_id"]),
        ({"ids": ["x"], "view": "outline"}, ["ids", "view"]),
        ({"external_id": "1"}, ["external_id", "source"]),
        ({"item_id": "x", "source": "local"}, ["external_id", "source"]),
        ({}, ["item_id", "external_id", "ids"]),
    ],
    ids=lambda v: str(v)[:40],
)
def test_get_item_refuses_parameters_that_do_not_go_together_by_name(
    client: TestClient,  # noqa: F811
    params: dict[str, object],
    fields: list[str],
) -> None:
    r = _get(client, **params)
    assert r.status_code == 422, r.text
    assert all(f in r.json()["message"] for f in fields), r.json()


@pytest.mark.parametrize("name", ["q", "remote", "sort", "ids", "external_id"])
def test_find_items_takes_no_search_options(client: TestClient, name: str) -> None:  # noqa: F811
    r = _find(client, **{name: "a"})
    assert r.status_code == 422 and r.json()["details"]["field"] == name


def test_search_takes_no_list_filters(client: TestClient) -> None:  # noqa: F811
    r = _search(client, q="a", is_task="true")
    assert r.status_code == 422 and r.json()["details"]["field"] == "is_task"


def test_external_id_reads_a_synced_item_and_says_when_there_is_none(client: TestClient) -> None:  # noqa: F811
    asyncio.run(
        client.app.state.service.cache.upsert_item(
            id="01GHITEM00000000000000000", source="local", external_id="local-1", title="Mirrored"
        )
    )
    hit = _get(client, source="local", external_id="local-1").json()
    assert hit["item"]["title"] == "Mirrored"
    assert hit["item"] == _get(client, item_id=hit["item"]["id"]).json()["item"]
    miss = _get(client, source="local", external_id="nope")
    assert miss.status_code == 404 and miss.json()["code"] == "not_found"
    unknown = _get(client, source="nosuchsource", external_id="1")
    assert unknown.status_code == 404 and unknown.json()["code"] == "unknown_source"


def test_text_ranks_and_carries_snippets_and_the_searched_sources(client: TestClient) -> None:  # noqa: F811
    _add(client, "Buy needle thread")
    _add(client, "Unrelated")
    body = _search(client, q="needle").json()
    assert [i["title"] for i in body["items"]] == ["Buy needle thread"]
    assert "[needle]" in body["items"][0]["snippet"]
    assert body["next_cursor"] is None and body["searched_sources"][0]["name"] == "local"
    assert body["remote_hits"] == [] and "did_you_mean" not in body


def test_a_plain_listing_has_no_search_facts(client: TestClient) -> None:  # noqa: F811
    _add(client, "Plain")
    body = _find(client).json()
    assert not {"searched_sources", "remote_hits", "did_you_mean", "snippet"} & (
        set(body) | set(body["items"][0])
    )


def test_every_way_of_reading_returns_the_same_row(client: TestClient) -> None:  # noqa: F811
    item_id = _add(client, "Needle row", tags=["red"])
    client.patch(f"/api/v1/items/{item_id}", json={"pinned": True}, headers=H)
    rows = {
        "list": _find(client).json()["items"],
        "ids": _get(client, ids=[item_id]).json()["items"],
        # A local item's provider id is its own id.
        "external": [_get(client, source="local", external_id=item_id).json()["item"]],
        "text": _search(client, q="needle").json()["items"],
    }
    shapes = {
        mode: {k: v for k, v in found[0].items() if k != "snippet"} for mode, found in rows.items()
    }
    assert shapes["list"]["tag_names"] == ["red"] and shapes["list"]["pinned"] is True
    for mode, shape in shapes.items():
        assert shape == shapes["list"], mode


def test_text_pages_with_limit_and_cursor_and_filters_by_source(client: TestClient) -> None:  # noqa: F811
    for n in range(3):
        _add(client, f"needle {n}")
    first = _search(client, q="needle", limit=2).json()
    assert len(first["items"]) == 2 and first["next_cursor"] is not None
    rest = _search(client, q="needle", limit=2, cursor=first["next_cursor"]).json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    other = _search(client, q="thread", limit=2, cursor=first["next_cursor"])
    assert other.status_code == 422
    assert _search(client, q="needle", source="github").json()["items"] == []


def test_ids_sent_as_one_comma_list_are_refused_not_matched_to_nothing(client: TestClient) -> None:  # noqa: F811
    first, second = _add(client, "First"), _add(client, "Second")
    joined = _get(client, ids=f"{first},{second}")
    assert joined.status_code == 422, joined.text[:200]
    assert joined.json()["details"]["field"] == "ids"
    repeated = _get(client, ids=[first, second])
    assert [i["id"] for i in repeated.json()["items"]] == [first, second]


def test_purging_by_a_comma_list_is_refused(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/archive/purge", json={"ids": "a,b"}, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "ids"
