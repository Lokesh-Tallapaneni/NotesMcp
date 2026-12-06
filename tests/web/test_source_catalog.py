"""The shell carries the provider catalog, so pages name providers from the registry."""

from __future__ import annotations

import html
import json
import re
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.aggregator.provider import SOURCE_STATES, SourceCard
from notesmcp.registry import lookup
from notesmcp.services.catalog import source_catalog
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _catalog(page: str) -> Any:
    found = re.search(r'<meta name="source-catalog" content="([^"]*)">', page)
    assert found, "the shell has no source-catalog meta element"
    return json.loads(html.unescape(found.group(1)))


@pytest.mark.parametrize("path", ["/today", "/tasks", "/sources"])
def test_every_shell_page_carries_the_catalog(client: TestClient, path: str) -> None:  # noqa: F811
    page = client.get(path, headers=H)
    assert page.status_code == 200
    assert _catalog(page.text) == source_catalog()


def test_the_catalog_lists_every_registered_provider_in_order() -> None:
    providers = source_catalog()["providers"]
    assert [p["name"] for p in providers] == list(lookup.names())
    for p in providers:
        spec = lookup.get(p["name"])
        assert p["title"] == spec.title
        assert p["short_code"] == spec.display.short_code
        assert p["hide_ref"] == spec.display.hide_ref
        assert p["family"] == spec.family
        assert p["capabilities"] == sorted(c.value for c in spec.capabilities)


def _card(**over: Any) -> SourceCard:
    fields: dict[str, Any] = {
        "name": "x",
        "identity": "",
        "is_remote": True,
        "items_total": 0,
        "assigned_to_me": 0,
        "last_sync_at": None,
        "last_sync_age_secs": None,
        "health": "green",
        "error": None,
    }
    return SourceCard(**{**fields, **over})


@pytest.mark.parametrize(
    "card",
    [
        _card(),
        _card(health="amber"),
        _card(health="red"),
        _card(health="grey"),
        _card(health="grey", is_remote=False),
        _card(unconfigured=True),
    ],
)
def test_every_state_a_source_reports_is_in_the_catalog(card: SourceCard) -> None:
    assert card.state in SOURCE_STATES
    assert source_catalog()["states"] == list(SOURCE_STATES)
