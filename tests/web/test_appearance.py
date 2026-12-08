"""The palette is saved on the server, so every browser and device opens in the same one."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app, restore_palette
from tests.web.conftest import _build_aggregator, client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
URL = "/api/v1/settings/appearance"


def test_graphite_is_the_palette_until_one_is_chosen(client: TestClient) -> None:  # noqa: F811
    assert client.get(URL).json() == {"palette": "graphite"}
    assert "data-palette" not in client.get("/today").text.split(">", 2)[1]


@pytest.mark.parametrize("palette", ["paper", "console"])
def test_a_chosen_palette_is_saved_and_drawn_on_the_next_page(
    client: TestClient,  # noqa: F811
    palette: str,
) -> None:
    r = client.put(URL, json={"palette": palette}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json() == {"palette": palette}
    assert client.get(URL).json() == {"palette": palette}
    assert f'<html lang="en" data-palette="{palette}">' in client.get("/today").text


def test_choosing_graphite_again_drops_the_attribute(client: TestClient) -> None:  # noqa: F811
    client.put(URL, json={"palette": "console"}, headers=H)
    client.put(URL, json={"palette": "graphite"}, headers=H)
    assert '<html lang="en">' in client.get("/today").text


@pytest.mark.parametrize("bad", ["neon", "", "Paper"])
def test_an_unknown_palette_is_refused_and_nothing_changes(
    client: TestClient,  # noqa: F811
    bad: str,
) -> None:
    client.put(URL, json={"palette": "paper"}, headers=H)
    r = client.put(URL, json={"palette": bad}, headers=H)
    assert r.status_code == 422
    assert r.json()["details"]["field"] == "palette"
    assert client.get(URL).json() == {"palette": "paper"}


def test_a_restart_opens_in_the_saved_palette() -> None:
    svc = asyncio.run(_build_aggregator())
    try:
        first = TestClient(create_app(service=svc))
        assert first.put(URL, json={"palette": "console"}, headers=H).status_code == 200
        restarted = create_app(service=svc)
        asyncio.run(restore_palette(restarted))
        page = TestClient(restarted).get("/today").text
        assert '<html lang="en" data-palette="console">' in page
    finally:
        asyncio.run(svc.cache.close())
