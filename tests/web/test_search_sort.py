"""C25: a text search sorts on the server and pages in that order.

Before, the page reordered the first 50 hits in the browser, so "Recently edited" only
shuffled the best 50 and anything past them could not be reached.
"""

from __future__ import annotations

from urllib.parse import urlencode

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
FIND = "/api/v1/queries/search"


def _add(client: TestClient, title: str, **extra: object) -> str:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": title, "is_task": True, **extra}, headers=H)
    return str(r.json()["id"])


def _find(client: TestClient, **params: object):  # noqa: F811
    return client.get(f"{FIND}?{urlencode(params, doseq=True)}", headers=H)


def _all_pages(client: TestClient, **params: object) -> list[str]:  # noqa: F811
    titles: list[str] = []
    cursor = None
    while True:
        extra = {"cursor": cursor} if cursor else {}
        body = _find(client, limit=2, **params, **extra).json()
        titles += [i["title"] for i in body["items"]]
        cursor = body["next_cursor"]
        if not cursor:
            return titles


def _seed(client: TestClient) -> dict[str, str]:  # noqa: F811
    ids = {
        "needle": _add(client, "needle"),
        "needle march": _add(client, "needle march", due="2027-03-01"),
        "needle january": _add(client, "needle january", due="2027-01-01"),
        "needle no date": _add(client, "needle no date"),
        "needle february": _add(client, "needle february", due="2027-02-01"),
    }
    # Edited last to first: "needle february" is the most recently edited.
    for title in ["needle no date", "needle", "needle march", "needle january", "needle february"]:
        client.patch(f"/api/v1/items/{ids[title]}", json={"body": "edited"}, headers=H)
    return ids


def test_recently_edited_pages_every_hit_newest_first(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    assert _all_pages(client, q="needle", sort="updated") == [
        "needle february",
        "needle january",
        "needle march",
        "needle",
        "needle no date",
    ]


def test_due_date_pages_every_hit_soonest_first_with_undated_last(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    titles = _all_pages(client, q="needle", sort="due")
    assert titles[:3] == ["needle january", "needle february", "needle march"]
    assert sorted(titles[3:]) == ["needle", "needle no date"]


def test_best_match_is_the_default_and_puts_the_exact_title_first(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    best = _all_pages(client, q="needle")
    assert best[0] == "needle" and len(best) == 5
    assert _all_pages(client, q="needle", sort="best") == best


def test_a_cursor_belongs_to_its_sort(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    first = _find(client, q="needle", limit=2, sort="updated").json()
    other = _find(client, q="needle", limit=2, sort="due", cursor=first["next_cursor"])
    assert other.status_code == 422, other.text


def test_an_unknown_sort_or_a_sort_on_a_listing_is_refused(client: TestClient) -> None:  # noqa: F811
    bad = _find(client, q="needle", sort="title")
    assert bad.status_code == 422 and "sort" in bad.text
    alone = client.get("/api/v1/queries/find-items?sort=updated", headers=H)
    assert alone.status_code == 422 and "sort" in alone.text
