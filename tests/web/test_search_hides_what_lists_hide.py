"""Search hides what every list hides: items in archived projects and items snoozed until later."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _item(client: TestClient, title: str, **fields: object) -> str:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": title, **fields}, headers=H)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _seed(client: TestClient) -> dict[str, str]:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "Old sprint"}, headers=H).json()["id"]
    ids = {
        "plain": _item(client, "Ledger plain", is_task=True, due="2020-01-01"),
        "shelved": _item(
            client, "Ledger shelved", is_task=True, due="2020-01-01", project_id=project
        ),
        "snoozed": _item(client, "Ledger snoozed", is_task=True, due="2020-01-01"),
    }
    later = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    r = client.patch(f"/api/v1/items/{ids['snoozed']}", json={"snoozed_until": later}, headers=H)
    assert r.status_code == 200, r.text
    assert (
        client.patch(f"/api/v1/projects/{project}", json={"archived": True}, headers=H).status_code
        == 200
    )
    return ids


def _found(client: TestClient, q: str) -> set[str]:  # noqa: F811
    r = client.get(f"/api/v1/queries/find-items?q={quote(q)}&limit=50&remote=off", headers=H)
    assert r.status_code == 200, r.text
    return {i["id"] for i in r.json()["items"]}


def _listed(client: TestClient) -> set[str]:  # noqa: F811
    r = client.get(
        "/api/v1/queries/find-items?is_task=true&done=false&due_before=2026-01-01&limit=50",
        headers=H,
    )
    return {i["id"] for i in r.json()["items"]}


def test_ranked_words_and_filter_only_queries_match_the_list(client: TestClient) -> None:  # noqa: F811
    ids = _seed(client)
    assert _listed(client) == {ids["plain"]}
    # Ranked full-text hits, the substring path and a filter-only query all agree with the list.
    assert _found(client, "ledger") == {ids["plain"]}
    assert _found(client, "ledg") == {ids["plain"]}
    assert _found(client, "is:overdue") == {ids["plain"]}


def test_an_archived_project_is_not_searched(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    assert _found(client, 'project:"Old sprint"') == set()


def test_is_snoozed_still_finds_snoozed_items(client: TestClient) -> None:  # noqa: F811
    ids = _seed(client)
    assert _found(client, "is:snoozed") == {ids["snoozed"]}
    assert _found(client, "ledger is:snoozed") == {ids["snoozed"]}


def test_is_archived_finds_what_the_archive_lists(client: TestClient) -> None:  # noqa: F811
    # The Archive filter searches through it; "archived" was not a search word, so it filtered
    # only the rows the page had loaded.
    ids = _seed(client)
    gone = _item(client, "Ledger archived", is_task=True)
    archived = client.patch(f"/api/v1/items/{gone}", json={"archived": True}, headers=H)
    assert archived.status_code == 200, archived.text
    r = client.get("/api/v1/queries/find-items?archived_only=true&limit=50", headers=H)
    archive = {i["id"] for i in r.json()["items"]}
    assert gone in archive and ids["plain"] not in archive
    # Ranked words, the substring path and the filter alone all keep to the Archive's rows.
    assert _found(client, "is:archived") == archive
    assert _found(client, "ledger is:archived") == archive & _found(client, "is:archived")
    assert gone in _found(client, "ledg is:archived") <= archive
