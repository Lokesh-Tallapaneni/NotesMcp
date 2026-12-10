# ruff: noqa: E501
"""Motion moves only transform and opacity, and nothing animates while the user types."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Every CSS transition that starts, by the class of its element and the property it animates.
WATCH = """() => { window.__runs = [];
  document.addEventListener('transitionrun', (e) => {
    window.__runs.push([String(e.target.className), e.propertyName]); }, true);
  window.__skeletons = 0;
  new MutationObserver((rs) => rs.forEach((r) => r.addedNodes.forEach((n) => {
    if (n.nodeType === 1 && n.closest && n.closest('#palette-preview') && n.classList.contains('skeleton'))
      window.__skeletons += 1; }))).observe(document.documentElement, { childList: true, subtree: true });
}"""


def _motion(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.add_init_script("(" + WATCH + ")()")
        page.goto(f"{seeded.base_url}/tree")
        page.wait_for_load_state("networkidle")
        page.locator(".seg button", has_text="Needs attention").click()
        page.wait_for_timeout(400)
        out["thumb"] = sorted({p for c, p in page.evaluate("window.__runs") if "seg-thumb" in c})
        page.goto(f"{seeded.base_url}/tasks")
        expect(page.locator(".task[data-id]").first).to_be_visible()
        page.wait_for_timeout(400)
        page.evaluate("window.__runs = []")
        page.locator("#filter").press_sequentially("Motion", delay=120)
        page.wait_for_timeout(900)
        out["typing_ink"] = [p for c, p in page.evaluate("window.__runs") if "tab-ink" in c]
        page.goto(f"{seeded.base_url}/projects")
        page.wait_for_load_state("networkidle")
        out["projects_ink"] = page.locator("#head-actions .tabs .tab-ink, .tabs .tab-ink").count()
        page.goto(f"{seeded.base_url}/today")
        page.keyboard.press("Control+k")
        box = page.locator("#palette-input")
        box.press_sequentially("Motion b", delay=60)
        expect(page.locator("#palette-preview b")).to_have_text("Motion beta")
        page.evaluate("window.__skeletons = 0")
        box.press("Backspace")
        box.press_sequentially("g", delay=150)
        expect(page.locator("#palette-preview b")).to_have_text("Motion gamma")
        page.wait_for_timeout(600)
        out["typing_skeletons"] = page.evaluate("window.__skeletons")
        browser.close()
    return out


async def test_thumbs_move_by_transform_and_nothing_moves_while_typing(seeded: Seeded) -> None:  # noqa: F811
    for name in ("Motion alpha", "Motion beta", "Motion gamma"):
        await seeded.svc.add_item(title=name, is_task=True)
    # Ten more, so the All open count drops from two digits to one as the filter narrows it.
    for i in range(10):
        await seeded.svc.add_item(title=f"Filler {i}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _motion(seeded))
    assert out == {
        "thumb": ["transform"],
        "typing_ink": [],
        "projects_ink": 1,
        "typing_skeletons": 0,
    }
