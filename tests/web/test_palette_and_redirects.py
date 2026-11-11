"""Command-palette feed and the legacy URL redirects."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401


def test_palette_lists_page_shortcuts_when_empty(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/cmdk").json()["items"]
    hrefs = {i["href"] for i in items if i["kind"] == "scope"}
    assert {"/today", "/tasks", "/inbox", "/settings", "/insights", "/map"} <= hrefs


def test_palette_filters_shortcuts_by_text(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/cmdk", params={"q": "tas"}).json()["items"]
    assert [i["href"] for i in items if i["kind"] == "scope"] == ["/tasks"]


def test_palette_bare_query_finds_items_and_links_to_the_item_page(client: TestClient) -> None:  # noqa: F811
    made = client.post("/api/items", json={"title": "Quarterly roadmap"}).json()
    items = client.get("/api/cmdk", params={"q": "roadmap"}).json()["items"]
    assert [i["href"] for i in items if i["kind"] == "item"] == [f"/item/{made['id']}"]


def test_palette_tag_prefix_links_into_search(client: TestClient) -> None:  # noqa: F811
    client.post("/api/items", json={"title": "t", "tags": ["priority"]})
    items = client.get("/api/cmdk", params={"q": "#prio"}).json()["items"]
    assert [i["href"] for i in items if i["kind"] == "tag"] == ["/search?q=%23priority"]


def test_palette_syntax_queries_offer_a_search_entry(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/cmdk", params={"q": "is:open #q4"}).json()["items"]
    run = [i for i in items if i["kind"] == "run"]
    assert run and run[0]["href"].startswith("/search?q=")


def test_palette_with_no_match_returns_only_shortcuts_or_nothing(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/cmdk", params={"q": "zzzzqqqq"}).json()["items"]
    assert [i for i in items if i["kind"] == "item"] == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("/console", "/today"),
        ("/console?q=roadmap", "/search?q=roadmap"),
        ("/dashboard", "/insights"),
        ("/tag/errand", "/search?q=%23errand"),
        ("/source/github", "/search?q=source%3Agithub"),
        ("/project/p1", "/tasks"),
    ],
)
def test_legacy_urls_redirect_to_the_new_pages(client: TestClient, old: str, new: str) -> None:  # noqa: F811
    r = client.get(old, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == new


def test_api_errors_share_one_envelope(client: TestClient) -> None:  # noqa: F811
    """Every error body is {code, message, details}."""
    cases = [
        client.get("/api/items/01NOSUCHITEM000000000000"),
        client.post("/api/create-project", json={"name": " "}),
        client.post("/api/sync-source", json={"name": "nosuch"}),
    ]
    for r in cases:
        assert r.status_code >= 400
        body = r.json()
        assert {"code", "message", "details"} <= set(body), body
