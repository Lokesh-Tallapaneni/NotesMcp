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


def test_settings_shows_source_cards(authed_client: TestClient) -> None:
    """The 'local' source card always renders — it's the only registered source in the fixture."""
    r = authed_client.get("/settings")
    assert r.status_code == 200
    assert 'data-section="source-local"' in r.text


def test_settings_shows_locked_banner_when_store_locked(authed_client: TestClient) -> None:
    """Fixture builds the store with master_key=None so the banner must render."""
    r = authed_client.get("/settings")
    assert r.status_code == 200
    assert "Credential store locked" in r.text
