"""Command-palette feed and the legacy URL redirects."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401


def test_an_empty_palette_leaves_the_pages_to_the_sidebar(client: TestClient) -> None:  # noqa: F811
    # The sidebar lists every page; an empty box shows commands, and pages come up as you type.
    items = client.get("/api/ui/palette").json()["items"]
    assert not [i for i in items if i["kind"] == "scope"]
    assert any(i["kind"] == "command" for i in items)


def test_a_typed_page_name_finds_the_page(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/ui/palette", params={"q": "insi"}).json()["items"]
    assert [i["href"] for i in items if i["kind"] == "scope"] == ["/insights"]


def test_palette_filters_shortcuts_by_text(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/ui/palette", params={"q": "tas"}).json()["items"]
    assert [i["href"] for i in items if i["kind"] == "scope"] == ["/tasks"]


def test_palette_bare_query_finds_items_and_links_to_the_item_page(client: TestClient) -> None:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "Quarterly roadmap", "is_task": True}).json()
    items = client.get("/api/ui/palette", params={"q": "roadmap"}).json()["items"]
    hit = [i for i in items if i["kind"] == "item"]
    assert [i["href"] for i in hit] == [f"/item/{made['id']}"] and hit[0]["id"] == made["id"]


def test_palette_reports_tasks_as_items_and_plain_notes_as_notes(client: TestClient) -> None:  # noqa: F811
    task = client.post("/api/v1/items", json={"title": "Ship roadmap", "is_task": True}).json()
    note = client.post("/api/v1/items", json={"title": "Roadmap notes", "is_task": False}).json()
    items = client.get("/api/ui/palette", params={"q": "roadmap"}).json()["items"]
    kinds = {i["id"]: i["kind"] for i in items if "id" in i}
    assert kinds == {task["id"]: "item", note["id"]: "note"}


def test_palette_finds_a_title_from_a_partial_word_the_index_cannot_prefix(
    client: TestClient,  # noqa: F811
) -> None:
    made = client.post("/api/v1/items", json={"title": "Payments API contract"}).json()
    items = client.get("/api/ui/palette", params={"q": "pay"}).json()["items"]
    assert made["id"] in [i.get("id") for i in items]


def test_palette_suggests_no_item_for_text_that_is_nowhere(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Payments API contract"})
    items = client.get("/api/ui/palette", params={"q": "qqqz"}).json()["items"]
    assert [i for i in items if "id" in i] == []


def test_palette_tag_prefix_links_into_search(client: TestClient) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "t", "tags": ["priority"]})
    items = client.get("/api/ui/palette", params={"q": "#prio"}).json()["items"]
    assert [i["href"] for i in items if i["kind"] == "tag"] == ["/search?q=%23priority"]


def test_palette_syntax_queries_offer_a_search_entry(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/ui/palette", params={"q": "is:open #q4"}).json()["items"]
    run = [i for i in items if i["kind"] == "run"]
    assert run and run[0]["href"].startswith("/search?q=")


def test_palette_with_no_match_returns_only_shortcuts_or_nothing(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/ui/palette", params={"q": "zzzzqqqq"}).json()["items"]
    assert [i for i in items if i["kind"] == "item"] == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("/console", "/today"),
        ("/console?q=roadmap", "/search?q=roadmap"),
        ("/dashboard", "/insights"),
        ("/tag/errand", "/search?q=%23errand"),
        ("/source/github", "/search?q=source%3Agithub"),
        ("/project/p1", "/projects/p1"),
    ],
)
def test_legacy_urls_redirect_to_the_new_pages(client: TestClient, old: str, new: str) -> None:  # noqa: F811
    r = client.get(old, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == new


def test_api_errors_share_one_envelope(client: TestClient) -> None:  # noqa: F811
    """Every error body is {code, message, details}."""
    cases = [
        client.get("/api/v1/items/01NOSUCHITEM000000000000"),
        client.post("/api/v1/projects", json={"name": " "}),
        client.post("/api/v1/sources/sync", json={"source": "nosuch"}),
    ]
    for r in cases:
        assert r.status_code >= 400
        body = r.json()
        assert {"code", "message", "details"} <= set(body), body


def test_every_page_the_palette_and_phone_bar_name_is_served(client: TestClient) -> None:  # noqa: F811
    # One list in core.paths feeds both, so a renamed page cannot leave a dead link behind.
    from notesmcp.core.paths import PAGES
    from notesmcp.services.appearance import PHONE_TABS

    for page in PAGES:
        r = client.get(page.href, follow_redirects=False)
        assert r.status_code in (200, 303), (page.href, r.status_code)
    assert set(PHONE_TABS) <= {p.key for p in PAGES}


def test_the_records_page_is_found_by_typing_its_name(client: TestClient) -> None:  # noqa: F811
    items = client.get("/api/ui/palette", params={"q": "recor"}).json()["items"]
    assert {"kind": "scope", "label": "Records", "sub": "", "href": "/records"} in items
