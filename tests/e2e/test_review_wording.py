# ruff: noqa: F811
"""Reviewing an agent's change reads the same everywhere: applied, Keep or Revert (design A07)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_live_activity import _make_history  # noqa: E402
from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e

BANNED = ("waiting for your review", "waiting for review", "Accept", "Keep or Undo", "Undone")


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        row = page.locator("#list .row", has_text="claude-laptop").first
        expect(row).to_be_visible()
        out["inbox_text"] = page.locator("#list").inner_text()
        out["inbox_buttons"] = row.locator("button").all_inner_texts()
        page.goto(f"{seeded.base_url}/activity")
        expect(page.locator("#list .row", has_text="Edited by an agent").first).to_be_visible()
        out["activity_text"] = page.locator("#list").inner_text()
        out["activity_buttons"] = page.locator("#list .row button").count()
        page.goto(f"{seeded.base_url}/agents")
        # The review mode is stated with the review rules, below the keys.
        expect(page.locator("#agent-rules")).to_contain_text("Review mode")
        out["agents_text"] = (
            page.locator("#top").inner_text() + page.locator("#agent-rules").inner_text()
        )
        page.goto(f"{seeded.base_url}/review")
        page.locator("#list .row", has_text="claude-laptop").first.get_by_role(
            "button", name="Revert"
        ).click()
        expect(page.locator(".toast.show", has_text="Reverted")).to_be_visible()
        browser.close()
    return out


async def test_review_wording_is_the_same_on_inbox_activity_and_agents(seeded: Seeded) -> None:
    await _make_history(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert "Applied · Keep or Revert" in out["inbox_text"]
    # C26: review by exception, one quiet Revert per row; Keep all is the only Keep.
    assert out["inbox_buttons"] == ["Revert"]
    # Activity is a read-only log: a waiting change points to Review instead of offering Revert.
    assert "Waiting for review" in out["activity_text"] and out["activity_buttons"] == 0
    assert "Review mode: Apply, let me check" in out["agents_text"]
    assert "Keep or Revert" in out["agents_text"]
    for key in ("inbox_text", "activity_text", "agents_text"):
        for banned in BANNED:
            assert banned not in out[key], (key, banned)
