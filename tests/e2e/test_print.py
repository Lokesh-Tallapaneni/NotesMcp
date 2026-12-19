"""Printing a page prints its content on white, without the app's sidebar, buttons or bars."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402,F401

pytestmark = pytest.mark.e2e

_LOOK = """() => {
  const visible = e => getComputedStyle(e).display !== 'none';
  const shown = s => { const e = document.querySelector(s); return !!e && visible(e); };
  const main = document.querySelector('.main');
  return {
    side: shown('.side'),
    fab: shown('.fab'),
    title: shown('#title-h'),
    mainLeft: Math.round(main.getBoundingClientRect().left),
    background: getComputedStyle(document.body).backgroundColor,
    buttons: [...document.querySelectorAll('.main .btn')].filter(visible).length,
  };
}"""


def _print_look(seeded: Seeded, media: str) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": 1280, "height": 900}, color_scheme="dark")
        page = context.new_page()
        page.goto(f"{seeded.base_url}/item/{seeded.note_id}")
        page.wait_for_function("() => document.getElementById('title-h').textContent.trim()")
        page.emulate_media(media=media)
        out: dict[str, Any] = page.evaluate(_LOOK)
        browser.close()
    return out


async def test_a_printed_page_is_its_content_on_white(seeded: Seeded) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _print_look(seeded, "print"))
    assert out == {
        "side": False,
        "fab": False,
        "title": True,
        "mainLeft": 0,
        "background": "rgb(255, 255, 255)",
        "buttons": 0,
    }


async def test_the_screen_still_shows_the_sidebar(seeded: Seeded) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _print_look(seeded, "screen"))
    assert out["side"] is True and out["mainLeft"] > 0
