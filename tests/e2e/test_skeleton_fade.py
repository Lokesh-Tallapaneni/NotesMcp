# ruff: noqa: F811
"""A list fades in when it replaces its skeleton, without a watcher on the whole document."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

RECORD = """(() => {
  window.__wide = 0; window.__faded = [];
  const observe = MutationObserver.prototype.observe;
  MutationObserver.prototype.observe = function (target, opts) {
    const page = target === document.documentElement || target === document.body;
    if (page && opts && opts.childList) window.__wide++;
    return observe.call(this, target, opts);
  };
  const add = DOMTokenList.prototype.add;
  DOMTokenList.prototype.add = function (...names) {
    if (names.includes('fill-in')) window.__faded.push(this.value);
    return add.apply(this, names);
  };
})()"""


def _flow(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900}, reduced_motion="no-preference"
        )
        context.add_init_script(RECORD)
        page = context.new_page()
        page.goto(f"{seeded.base_url}/archive")
        expect(page.locator("#list table.grid")).to_be_visible()
        page.wait_for_timeout(200)
        out = page.evaluate("() => ({ wide: window.__wide, faded: window.__faded.length })")
        browser.close()
        return out


async def test_the_archive_fades_in_without_watching_the_whole_page(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Old", is_task=True)
    await seeded.svc.archive_item(item.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert out["wide"] == 0, out
    assert out["faded"] >= 1, out
