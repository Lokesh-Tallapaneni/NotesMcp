# ruff: noqa: F811
"""C24: the New item dialog shows its syntax, reads 4pm, p1 and project:, and can add another."""

from __future__ import annotations

import asyncio
import datetime as dt
import re
from typing import Any
from zoneinfo import ZoneInfo

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_quick_add import _items_titled, _open_today  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    pw, browser, page = _open_today(seeded)
    try:
        home = page.request.post(
            f"{seeded.base_url}/api/v1/projects", data={"name": "Home"}, headers=HDR
        ).json()
        out["home"] = home["id"]
        page.reload()
        page.wait_for_selector("#capture-input")
        page.keyboard.press("c")
        dlg = page.locator("#new-item")
        dlg.wait_for()
        title = dlg.locator("input[name=title]")
        out["placeholder"] = title.get_attribute("placeholder")
        out["hint"] = dlg.locator("#ni-hint").inner_text()
        out["described"] = title.get_attribute("aria-describedby")
        out["chip_hint_empty"] = dlg.locator(".ni-chip-hint").is_visible()
        title.fill("Call Sam tomorrow 4pm p1 project:Home")
        chips = dlg.locator("#ni-chips")
        expect(chips).to_contain_text("Project Home")
        # The time shows in the browser's zone, which on a test box may differ from the server's.
        expect(chips).to_contain_text(re.compile(r"Due Tomorrow \d{1,2}:\d\d"))
        out["chips"] = chips.inner_text()
        out["chip_hint_with_chips"] = dlg.locator(".ni-chip-hint").is_visible()
        # Ctrl+Enter creates and keeps the dialog open for the next one.
        page.keyboard.press("Control+Enter")
        page.wait_for_selector(".toast.show")
        expect(title).to_have_value("")
        out["open_after"] = dlg.is_visible()
        out["focused"] = page.evaluate("document.activeElement.name")
        out["chips_after"] = chips.is_hidden()
        title.fill("Buy milk p4")
        dlg.get_by_role("button", name="Create and add another").click()
        expect(title).to_have_value("")
        title.fill("Last one")
        dlg.get_by_role("button", name="Create", exact=True).click()
        dlg.wait_for(state="hidden")
        out["zone"] = page.evaluate("document.querySelector('meta[name=server-zone]').content")
        out["sam"] = _items_titled(page, "Call Sam")
        out["milk"] = _items_titled(page, "Buy milk")
        out["last"] = len(_items_titled(page, "Last one"))
        out["toast"] = page.locator(".toast.show").first.inner_text()
    finally:
        browser.close()
        pw.stop()
    return out


async def test_the_dialog_shows_its_syntax_reads_it_and_adds_another(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(seeded))
    assert "4pm" in out["placeholder"] and "p1" in out["placeholder"], out
    assert "project:" in out["hint"] and "p1" in out["hint"] and "#tag" in out["hint"], out
    assert out["described"] == "ni-hint"
    # "Click a chip" pointed at nothing on an empty dialog; it shows once there is a chip.
    assert "chip" not in out["hint"], out
    assert out["chip_hint_empty"] is False and out["chip_hint_with_chips"] is True, out
    assert "Priority urgent" in out["chips"], out
    assert out["open_after"] is True and out["focused"] == "title" and out["chips_after"] is True
    assert len(out["sam"]) == 1, out
    sam = out["sam"][0]
    assert sam["project_id"] == out["home"] and sam["priority"] == "urgent", sam
    # "tomorrow 4pm" is read in the server's zone, like every day the server decides.
    zone = ZoneInfo(out["zone"])
    due = dt.datetime.fromisoformat(sam["due_at"].replace("Z", "+00:00")).astimezone(zone)
    assert (due.hour, due.minute) == (16, 0), sam["due_at"]
    assert due.date() == dt.datetime.now(zone).date() + dt.timedelta(days=1), sam["due_at"]
    assert len(out["milk"]) == 1 and out["milk"][0]["priority"] == "low", out["milk"]
    assert out["last"] == 1
