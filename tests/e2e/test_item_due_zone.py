"""A due date picked on the item page lands on that calendar day in the server's zone."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e._item_props import show_property  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e
HEADERS = {"X-Requested-With": "NotesMCP"}


@pytest.fixture(params=["Pacific/Kiritimati", "Pacific/Auckland", "UTC", "Pacific/Honolulu"])
async def zoned(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[str, str]]:
    monkeypatch.setenv("NOTESMCP_TIMEZONE", request.param)
    svc = await _build_aggregator()
    async with LiveServer(create_app(service=svc)) as server:
        yield f"http://{server.authority}", request.param


def _pick(base: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900}, timezone_id="America/Los_Angeles"
        )
        page = ctx.new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Dated", "is_task": True}, headers=HEADERS
        ).json()["id"]
        page.goto(f"{base}/item/{made}")
        show_property(page, "Due date")
        dialog = page.get_by_role("dialog", name="Due date")
        dialog.get_by_label("Type a date").fill("2031-03-14")
        dialog.locator("#dp-preview", has_text="in").wait_for()
        page.keyboard.press("Enter")
        page.locator("#due-btn", has_text="Mar").wait_for()
        due = str(
            page.request.get(f"{base}/api/v1/items/{made}", headers=HEADERS).json()["item"][
                "due_at"
            ]
        )
        browser.close()
    return due


async def test_a_picked_due_date_is_that_day_in_the_servers_zone(zoned: tuple[str, str]) -> None:
    base, zone = zoned
    due = await asyncio.to_thread(_in_browser_thread, lambda: _pick(base))
    assert datetime.fromisoformat(due).astimezone(ZoneInfo(zone)).date().isoformat() == "2031-03-14"
