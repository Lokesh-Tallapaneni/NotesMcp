"""Today offers Upcoming only when something is due in the next seven days, and says how much."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402,F401

pytestmark = pytest.mark.e2e


def _link(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/today")
        expect(page.locator("#act")).to_be_attached()
        page.wait_for_load_state("networkidle")
        link = page.locator("#see-upcoming")
        out = {"visible": link.is_visible(), "text": link.inner_text() if link.is_visible() else ""}
        browser.close()
    return out


async def test_see_upcoming_waits_for_something_due_and_counts_it(seeded: Seeded) -> None:  # noqa: F811
    nothing = await asyncio.to_thread(_in_browser_thread, lambda: _link(seeded.base_url))
    soon = datetime.now(UTC) + timedelta(days=3)
    for n in range(2):
        await seeded.svc.add_item(title=f"Soon {n}", is_task=True, due_at=soon)
    some = await asyncio.to_thread(_in_browser_thread, lambda: _link(seeded.base_url))
    assert nothing == {"visible": False, "text": ""}
    assert some == {"visible": True, "text": "See upcoming: 2 due in the next 7 days"}
