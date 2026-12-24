# ruff: noqa: F811
"""A save that ends after another note opened never reports in that note's editor."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._waits import wait_for_held  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _late_save(seeded: Seeded, first: str, second: str, fails: bool) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={first}")
        held: list[Any] = []
        page.route(
            f"**/api/v1/items/{first}",
            lambda route: (
                held.append(route) if route.request.method == "PATCH" else route.continue_()
            ),
        )
        page.locator("#note-pane article.doc").get_by_text("Alpha").click()
        page.locator("#note-body").press("End")
        page.locator("#note-body").type(" more")
        page.locator(f'[data-note="{second}"]').click()
        expect(page.locator("#note-pane .note-title")).to_have_text("Other note")
        wait_for_held(page, held)
        page.locator("#note-pane article.doc").get_by_text("Beta").click()
        expect(page.locator("#note-body")).to_be_focused()
        if fails:
            held[0].fulfill(
                status=500, content_type="application/json", body='{"detail": "Disk is full"}'
            )
        else:
            held[0].continue_()
        page.wait_for_timeout(400)
        out = {
            "saved": page.locator("#note-saved").inner_text(),
            "err": page.locator("#note-err").inner_text(),
            "toasts": page.locator(".toast").all_inner_texts(),
        }
        browser.close()
    return out


@pytest.mark.parametrize("fails", [False, True])
async def test_a_late_save_never_reports_in_the_open_note(seeded: Seeded, fails: bool) -> None:
    first = await seeded.svc.add_item(title="First note", body="Alpha", is_task=False)
    second = await seeded.svc.add_item(title="Other note", body="Beta", is_task=False)
    out = await asyncio.to_thread(
        _in_browser_thread,
        lambda: _late_save(seeded, str(first.id), str(second.id), fails),
    )
    assert out["saved"] == "" and out["err"] == "", out
    # A failure still reaches the person, naming the note it belongs to.
    assert any("Could not save First note" in t for t in out["toasts"]) is fails, out
