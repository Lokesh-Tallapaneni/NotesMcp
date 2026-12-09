"""The tag list filters by name on the server, so a tag beyond the first page can be found."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, *names: str) -> None:  # noqa: F811
    for name in names:
        assert client.post("/api/v1/tags", json={"name": name}, headers=H).status_code in (200, 201)


def test_q_keeps_tags_whose_name_contains_it_across_every_page(client: TestClient) -> None:  # noqa: F811
    _make(client, *(f"filler-{n}" for n in range(30)), "Zebra-Late", "late-night")
    r = client.get("/api/v1/tags", params={"q": "LATE", "limit": 1}, headers=H).json()
    assert r["total"] == 2 and len(r["items"]) == 1 and r["next_cursor"]
    nxt = client.get(
        "/api/v1/tags", params={"q": "LATE", "limit": 1, "cursor": r["next_cursor"]}, headers=H
    ).json()
    assert {t["name"] for t in r["items"] + nxt["items"]} == {"zebra-late", "late-night"}


def test_a_blank_q_lists_every_tag(client: TestClient) -> None:  # noqa: F811
    _make(client, "alpha", "beta")
    every = client.get("/api/v1/tags", headers=H).json()["total"]
    assert client.get("/api/v1/tags", params={"q": "  "}, headers=H).json()["total"] == every


def test_a_cursor_from_another_q_is_refused(client: TestClient) -> None:  # noqa: F811
    _make(client, "late-a", "late-b")
    first = client.get("/api/v1/tags", params={"q": "late", "limit": 1}, headers=H).json()
    r = client.get("/api/v1/tags", params={"q": "other", "cursor": first["next_cursor"]}, headers=H)
    assert r.status_code == 422, r.text
