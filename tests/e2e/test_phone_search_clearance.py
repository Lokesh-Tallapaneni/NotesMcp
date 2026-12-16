# ruff: noqa: F811
"""On a phone, a banner at the top of the page leaves room for the search icon in the corner."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

_OVERLAPS = """(sel) => {
  const el = document.querySelector(sel);
  el.hidden = false;
  document.querySelector('#main').prepend(el);
  const a = el.getBoundingClientRect();
  const b = document.querySelector('.phone-search').getBoundingClientRect();
  return a.right > b.left && a.left < b.right && a.bottom > b.top && a.top < b.bottom;
}"""


def _overlaps(seeded: Seeded, selector: str) -> bool:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector(".phone-search")
        hit = bool(page.evaluate(_OVERLAPS, selector))
        browser.close()
    return hit


@pytest.mark.parametrize("selector", ["#whats-new", "#live-note"])
async def test_a_banner_does_not_sit_under_the_phone_search_icon(
    seeded: Seeded, selector: str
) -> None:
    hit = await asyncio.to_thread(_in_browser_thread, lambda: _overlaps(seeded, selector))
    assert not hit, selector


_HEADER_HITS = """() => {
  const icon = document.querySelector('.phone-search').getBoundingClientRect();
  const sel = '.topbar button, .topbar a, .page-head button, .page-head a';
  return [...document.querySelectorAll(sel)]
    .filter((el) => el.offsetParent && !el.closest('.phone-search'))
    .filter((el) => {
      const r = el.getBoundingClientRect();
      const across = r.right > icon.left && r.left < icon.right;
      return across && r.bottom > icon.top && r.top < icon.bottom;
    })
    .map((el) => el.textContent.trim() || el.getAttribute('aria-label'));
}"""


def _header_hits(seeded: Seeded, path: str, width: int) -> list[str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}{path.format(note=seeded.note_id)}")
        page.wait_for_load_state("networkidle")
        hits: list[str] = page.evaluate(_HEADER_HITS)
        browser.close()
    return hits


@pytest.mark.parametrize("width", [390, 599, 600, 768, 839])
@pytest.mark.parametrize("path", ["/item/{note}", "/tasks", "/notes"])
async def test_no_header_control_sits_under_the_phone_search_icon(
    seeded: Seeded, path: str, width: int
) -> None:
    hits = await asyncio.to_thread(_in_browser_thread, lambda: _header_hits(seeded, path, width))
    assert hits == [], (path, width)
