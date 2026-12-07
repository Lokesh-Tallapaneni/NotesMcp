"""A misspelt query parameter on a JSON API route is a 422 naming it, never a silent no-op."""

from __future__ import annotations

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def test_a_misspelt_filter_is_refused_with_the_accepted_names(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/v1/queries/find-items?projectid=P1", headers=H)
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation" and "projectid" in body["message"]
    assert "project_id" in body["message"]


def test_known_filters_still_work(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/v1/queries/find-items?is_task=true&limit=5", headers=H)
    assert r.status_code == 200


def test_a_page_url_keeps_its_query_for_the_browser(client: TestClient) -> None:  # noqa: F811
    assert client.get("/search?q=milk&anything=1").status_code == 200
