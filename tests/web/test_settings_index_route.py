"""Settings index — schema-driven rendering, master-key gate."""

from __future__ import annotations

from veloce import TestClient


def test_settings_requires_session(client: TestClient) -> None:
    r = client.get("/settings", follow_redirects=False)
    assert r.status_code == 303
    assert "/settings/login" in r.headers["location"]


def test_settings_renders_with_session(authed_client: TestClient) -> None:
    r = authed_client.get("/settings")
    assert r.status_code == 200
    assert "Settings" in r.text


def test_settings_page_is_a_shell_with_a_csrf_meta(authed_client: TestClient) -> None:
    r = authed_client.get("/settings")
    assert r.status_code == 200
    assert 'name="csrf"' in r.text and "/static/settings.js?v=" in r.text


def test_settings_sources_api_lists_cards_and_the_locked_flag(authed_client: TestClient) -> None:
    data = authed_client.get("/api/v1/settings/sources").json()
    assert data["locked"] is True
    assert [(s["name"], s["kind"]) for s in data["sources"]] == [("local", "service")]


def test_settings_api_requires_a_session(client: TestClient) -> None:
    r = client.get("/api/v1/settings/sources", follow_redirects=False)
    assert r.status_code == 401 and r.json()["code"] == "session_required"
