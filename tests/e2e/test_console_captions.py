# ruff: noqa: E501, F811
"""Console's caption face is mono; a caption that is a sentence or a list of names keeps the interface face."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

CONSOLE = "() => { document.documentElement.dataset.palette = 'console'; }"
FACE = "(e) => getComputedStyle(e).fontFamily"


def _today_captions(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.evaluate(CONSOLE)
        rel = page.locator(".chain-rel", has_text="waits on").first
        expect(rel).to_be_visible()
        out["rel_face"] = rel.evaluate(FACE)
        out["rel_heights"] = page.locator(".chain-rel").evaluate_all(
            "(els) => els.map((e) => Math.round(e.getBoundingClientRect().height))"
        )
        names = page.locator("#recent .meta", has_text="and ").first
        expect(names).to_be_visible()
        out["names_face"] = names.evaluate(FACE)
        out["caption_face"] = page.locator(".meta").first.evaluate(FACE)
        page.goto(f"{seeded.base_url}/activity")
        page.evaluate(CONSOLE)
        repeat = page.locator("#list .meta", has_text="and ").first
        expect(repeat).to_be_visible()
        out["activity_names_face"] = repeat.evaluate(FACE)
        browser.close()
    return out


async def test_console_keeps_sentence_captions_in_the_interface_face(seeded: Seeded) -> None:
    svc = seeded.svc
    a = await svc.add_item(title="Sign the lease", is_task=True)
    b = await svc.add_item(title="Order the desks", is_task=True)
    c = await svc.add_item(title="Move in", is_task=True)
    await svc.add_dependency(a.id, b.id)
    await svc.add_dependency(b.id, c.id)
    for n in range(6):
        await svc.add_item(title=f"Box {n}")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today_captions(seeded))
    # Short meta stays in Console's mono caption face; sentences and name lists do not.
    assert "Mono" in out["caption_face"]
    assert "Mono" not in out["rel_face"]
    assert "Mono" not in out["names_face"]
    assert "Mono" not in out["activity_names_face"]


async def test_console_waits_on_stays_on_one_line(seeded: Seeded) -> None:
    svc = seeded.svc
    a = await svc.add_item(title="Sign the lease", is_task=True)
    b = await svc.add_item(title="Order the desks", is_task=True)
    c = await svc.add_item(title="Move in", is_task=True)
    await svc.add_dependency(a.id, b.id)
    await svc.add_dependency(b.id, c.id)
    for n in range(6):
        await svc.add_item(title=f"Box {n}")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today_captions(seeded))
    # "waits on" broke onto two lines (32 px instead of 16) and the chain rows looked uneven.
    assert max(out["rel_heights"]) <= 16, out["rel_heights"]
