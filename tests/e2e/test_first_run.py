"""First run in a browser: /setup with the console token, then a Get started Today (design C02)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e
MINE = "first-run-password-1"


@pytest.fixture
async def fresh(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[str, str]]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "first-run-test-master-key")
    svc = await _build_aggregator()
    app = create_app(service=svc)
    async with LiveServer(app) as live:
        yield f"http://{live.authority}", str(app.state.setup_token)


def _flow(base: str, token: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        # without the token the page explains itself
        page.goto(f"{base}/setup")
        out["blocked"] = page.locator("h1").inner_text()
        # with it: choose a password, then the access steps (signed in), then Welcome
        page.goto(f"{base}/setup?token={token}")
        page.fill("input[name=password]", MINE)
        page.fill("input[name=confirm]", MINE)
        page.get_by_role("button", name="Set password and continue").click()
        page.wait_for_url("**/settings/next-steps")
        page.locator("[data-reach-first]").get_by_role("button", name="Continue").click()
        page.locator("[data-reach-first]").get_by_role("button", name="Finish").click()
        page.wait_for_url("**/welcome")
        out["account_row"] = page.locator("#account").is_visible()
        # an empty workspace is one Get started card, not nine empty blocks
        page.goto(f"{base}/today")
        expect(page.locator("#getstarted")).to_be_visible()
        out["cols_hidden"] = page.locator("#today-lists").is_hidden()
        out["steps"] = page.locator("#getstarted li").count()
        # the first task makes the card go away
        page.fill("#capture-input", "My first task")
        page.keyboard.press("Enter")
        expect(page.locator("#getstarted")).to_be_hidden()
        out["cols_after"] = page.locator("#today-lists").is_visible()
        browser.close()
    return out


async def test_s06_setup_then_get_started_then_first_task(fresh: tuple[str, str]) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(*fresh))
    assert out["blocked"] == "Finish setting up NotesMCP"
    assert out["account_row"] is True
    assert out["cols_hidden"] is True and out["steps"] == 3 and out["cols_after"] is True
