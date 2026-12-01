# ruff: noqa: E501, F811
"""Reduced motion keeps fades and colour and drops movement (design B01)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

PROBE = """() => {
  const make = (html) => { const d = document.createElement('div'); d.innerHTML = html; document.body.appendChild(d); return d.firstElementChild; };
  const toast = make('<div class="toast show">x</div>');
  const btn = make('<button class="btn">b</button>');
  const skeleton = make('<div class="skeleton"></div>');
  const dlg = make('<dialog id="probe-dlg">hi</dialog>');
  dlg.show();
  const cs = (el) => getComputedStyle(el);
  return {
    toastProps: cs(toast).transitionProperty, toastDuration: cs(toast).transitionDuration, toastTransform: cs(toast).transform,
    btnProps: cs(btn).transitionProperty, skeletonAnimation: getComputedStyle(skeleton, '::after').animationName, dialogAnimation: cs(dlg).animationName,
    side: cs(document.getElementById('side')).transitionProperty,
  };
}"""


def _probe(seeded: Seeded, reduce: bool) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(
            reduced_motion="reduce" if reduce else "no-preference",
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.new_page()
        page.goto(f"{seeded.base_url}/today")
        out = page.evaluate(PROBE)
        browser.close()
    return out


async def test_s01_to_s04_reduced_motion_keeps_fades_and_drops_movement(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _probe(seeded, True))
    for key in ("toastProps", "btnProps", "side"):
        assert "transform" not in out[key] and "top" not in out[key], (key, out[key])
    assert "opacity" in out["toastProps"] and out["toastDuration"] != "0s"
    assert out["toastTransform"] == "none"
    assert out["skeletonAnimation"] == "none"
    assert out["dialogAnimation"] == "dialog-fade"


async def test_s05_without_the_preference_the_original_motion_remains(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _probe(seeded, False))
    assert "transform" in out["toastProps"] and out["dialogAnimation"] == "dialog-in"
    assert out["skeletonAnimation"] == "sk"
