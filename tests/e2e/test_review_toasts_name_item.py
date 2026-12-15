# ruff: noqa: F811
"""Keep and Undo toasts on Review and Activity name the item they acted on (D-B14)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security.scope import acting_as  # noqa: E402
from tests.e2e.test_live_activity import AGENT  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _toast(page: Any, text: str) -> str:
    toast = page.locator(".toast.show", has_text=text).first
    expect(toast).to_be_visible()
    return str(toast.inner_text())


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        # C26: a row has no Keep button; A keeps the focused row.
        page.locator("#list .row", has_text="Kept by you").focus()
        page.keyboard.press("a")
        out["kept"] = _toast(page, "Kept")
        page.locator("#list .row", has_text="Undone in Review").get_by_role(
            "button", name="Undo"
        ).click()
        out["undone"] = _toast(page, "Undone")
        page.goto(f"{seeded.base_url}/activity")
        page.locator("#list .row", has_text="Undone in Activity").locator(
            "[data-act-revert]"
        ).click()
        out["activity"] = _toast(page, "Undone: Undone in Activity")
        browser.close()
    return out


async def test_keep_and_undo_toasts_name_the_item(seeded: Seeded) -> None:
    svc = seeded.svc
    with acting_as(AGENT):
        for title in ("Kept by you", "Undone in Review", "Undone in Activity"):
            await svc.add_item(title=title, is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["kept"].startswith("Kept: Kept by you"), out
    assert out["undone"].startswith("Undone: Undone in Review"), out
    assert out["activity"].startswith("Undone: Undone in Activity"), out
