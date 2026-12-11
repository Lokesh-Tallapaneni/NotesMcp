# ruff: noqa: F811
"""Completing a task ticks at once and keeps focus; a refusal puts the circle back (STA-8)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

BULK = "**/api/v1/bulk/apply"
STATE = """el => ({ glyph: el.querySelector('svg').getAttribute('class'),
                    waiting: el.getAttribute('aria-disabled'), disabled: el.disabled,
                    focused: document.activeElement === el })"""


def _tick(seeded: Seeded, path: str, row: str, title: str, refuse: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}{path}")
        button = page.locator(row, has_text=title).locator(".status-btn")
        button.wait_for()
        held: list[Any] = []
        page.route(BULK, lambda r: held.append(r))
        button.focus()
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        out["pending"] = button.evaluate(STATE)
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        out["requests"] = len(held)
        if refuse:
            held[0].fulfill(status=500, json={"error": {"code": "boom", "message": "Down"}})
            expect(button).not_to_have_attribute("aria-disabled", "true")
            out["after"] = button.evaluate(STATE)
        else:
            held[0].continue_()
            # Today lists a finished task under "Done today", so watch its Complete button go.
            expect(button).to_have_count(0)
        browser.close()
    return out


@pytest.mark.parametrize(("path", "row"), [("/today", ".row"), ("/tasks", ".task")])
async def test_completing_ticks_before_the_server_answers(
    seeded: Seeded, path: str, row: str
) -> None:
    title = f"Tick at once {path}"
    await seeded.svc.add_item(
        title=title, is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
    )
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _tick(seeded, path, row, title, refuse=False)
    )
    assert out["pending"] == {
        "glyph": "st st-done",
        "waiting": "true",
        "disabled": False,
        "focused": True,
    }, out
    assert out["requests"] == 1, out


async def test_a_refused_completion_puts_the_circle_back(seeded: Seeded) -> None:
    title = "Tick refused"
    await seeded.svc.add_item(
        title=title, is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
    )
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _tick(seeded, "/today", ".row", title, refuse=True)
    )
    assert out["pending"]["glyph"] == "st st-done", out
    assert out["after"]["glyph"] == "st st-open" and out["after"]["waiting"] is None, out
