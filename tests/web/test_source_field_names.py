"""Per-source state has one name per fact on every route that reports it."""

from __future__ import annotations

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
STATES = {"ok", "stale", "failing", "not_configured"}


def test_source_cards_report_state_not_a_health_light(client) -> None:  # noqa: F811
    [card] = client.get("/api/v1/sources", headers=H).json()["sources"]
    assert card["state"] in STATES
    assert {"name", "is_remote", "last_sync_age_secs"} <= set(card)
    assert "health" not in card and "unconfigured" not in card


def test_nav_sources_use_the_card_names(client) -> None:  # noqa: F811
    [source] = client.get("/api/v1/nav/counts", headers=H).json()["sources"]
    assert set(source) == {
        "name",
        "state",
        "last_sync_age_secs",
        "is_remote",
        "title",
        "short_code",
        "hide_ref",
    }
    assert source["state"] in STATES


def test_health_names_each_remote_source_state_with_the_same_words(client) -> None:  # noqa: F811
    body = client.get("/api/v1/health", headers=H).json()
    assert set(body["sources"].values()) <= STATES
