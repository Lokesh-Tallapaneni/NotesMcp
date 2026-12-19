"""An agent says in one line what it does; peers and the person read it beside its name."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.web.app import create_app
from tests.databases import make_cache
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "cards.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_register_keeps_what_an_agent_says_it_does(cache: UnifiedCache) -> None:
    me = await messaging.register(
        cache, prefix="amy", display_name="Builder", about="Runs the tests in the api repo"
    )
    assert me.about == "Runs the tests in the api repo"
    assert await cache.agents.list_agent_cards() == {"amy": "Runs the tests in the api repo"}


async def test_registering_again_without_about_keeps_it_and_empty_removes_it(
    cache: UnifiedCache,
) -> None:
    await messaging.register(cache, prefix="amy", display_name="Builder", about="Runs tests")
    again = await messaging.register(cache, prefix="amy", display_name="Builder")
    assert again.about == "Runs tests"
    cleared = await messaging.register(cache, prefix="amy", display_name="Builder", about="  ")
    assert cleared.about is None
    assert await cache.agents.list_agent_cards() == {}


@pytest.mark.parametrize("about", ["x" * 161, "line one\nline two", "tab\there"])
async def test_an_about_must_be_one_short_printable_line(cache: UnifiedCache, about: str) -> None:
    with pytest.raises(ValidationError) as caught:
        await messaging.register(cache, prefix="amy", display_name="Builder", about=about)
    assert caught.value.field == "about"
    assert await cache.agents.list_agent_cards() == {}


def test_register_and_list_agents_return_the_card() -> None:
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    r = client.post(
        "/api/v1/messages/peers/me", json={"display_name": "Solo", "about": "Plans releases"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["about"] == "Plans releases"
    listed: dict[str, Any] = client.get("/api/v1/messages/peers").json()
    assert [(a["display_name"], a["about"]) for a in listed["items"]] == [
        ("Solo", "Plans releases")
    ]
    bad = client.post("/api/v1/messages/peers/me", json={"display_name": "Solo", "about": 5})
    assert bad.status_code == 422
