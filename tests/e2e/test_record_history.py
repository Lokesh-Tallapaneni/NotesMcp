# ruff: noqa: F811
"""A record's page shows its History: who changed which field from what to what, and when."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security.scope import Actor, acting_as  # noqa: E402
from notesmcp.services import records  # noqa: E402
from tests.e2e.test_records_ui import World, _browse, world  # noqa: E402, F401

pytestmark = pytest.mark.e2e
AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")


async def test_the_record_page_shows_who_changed_what_and_when(world: World) -> None:
    google = world.ids["google"]
    with acting_as(AGENT):
        await records.write_record(
            world.svc,
            world.project,
            "Company",
            {"website": "google.com"},
            record_id=google,
            author="claude-desktop",
        )

    def flow(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/record/{google}")
        hist = page.locator("#rec-hist .hist")
        expect(hist).to_have_count(2)
        out["rows"] = [t.replace("\n", " ") for t in hist.all_inner_texts()]
        out["sub"] = page.locator("#sub").inner_text()
        tabs = page.get_by_role("tablist", name="Who")
        tabs.get_by_role("tab", name="Agents").click()
        out["agents"] = hist.all_inner_texts()
        tabs.get_by_role("tab", name="People").click()
        out["people"] = hist.all_inner_texts()
        out["selected"] = tabs.get_by_role("tab", name="People").get_attribute("aria-selected")
        return out

    out = await asyncio.to_thread(_browse, world, flow)
    newest, first = out["rows"]
    assert "claude-desktop changed Website from g.co to google.com" in newest, out
    assert "You created this record" in first, out
    assert "Changed by claude-desktop" in out["sub"], out
    assert len(out["agents"]) == 1 and "claude-desktop" in out["agents"][0], out
    assert len(out["people"]) == 1 and "You created" in out["people"][0], out
    assert out["selected"] == "true"
