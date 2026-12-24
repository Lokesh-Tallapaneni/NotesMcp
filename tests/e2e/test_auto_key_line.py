"""An automatic master key is one quiet line that leads to the fix and can be hidden for a week."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.credentials.master_key import MasterKey  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
async def auto_key(tmp_path: Path) -> AsyncIterator[str]:
    svc = await _build_aggregator()
    key = MasterKey(value="x" * 43, source="auto", path=tmp_path / "master.key")
    async with LiveServer(create_app(service=svc, master_key=key)) as server:
        yield f"http://{server.authority}"


def _flow(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/today")
        line = page.locator(".auto-key-banner")
        expect(line).to_be_visible()
        out["role"] = line.get_attribute("role")
        out["height"] = line.bounding_box()["height"]  # type: ignore[index]
        out["fix_href"] = line.get_by_role("link", name="Set your own key").get_attribute("href")
        line.get_by_role("button", name="Hide for a week").click()
        expect(line).to_be_hidden()
        page.goto(f"{base}/tasks")
        out["hidden_on_the_next_page"] = page.locator(".auto-key-banner").is_hidden()
        # A week later it is back.
        page.evaluate("localStorage.setItem('nm-auto-key-hidden-until', String(Date.now() - 1))")
        page.reload()
        out["back_after_a_week"] = page.locator(".auto-key-banner").is_visible()
        browser.close()
    return out


def _master_tab(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/settings/login?next=/settings%3Ftab%3Dprofile")
        page.fill("input[name=passphrase]", "x" * 43)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings?tab=profile")
        line = page.locator(".auto-key-banner")
        expect(line).to_be_visible()
        page.locator("#tab-master").click()
        expect(page.locator("[data-master-open]")).to_be_visible()
        out = {
            "top": page.locator("#tabs").bounding_box(),
            "shown": line.is_visible(),
            "own_hide_button": page.locator("[data-auto-key-hide]:visible").count(),
        }
        page.locator("#tab-profile").click()
        expect(page.locator("#me-form")).to_be_visible()
        out["top_after"] = page.locator("#tabs").bounding_box()
        browser.close()
    return out


async def test_the_line_stays_put_on_the_master_key_tab(auto_key: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _master_tab(auto_key))
    # Hiding it there moved every tab under the pointer; it stays, and is the one place to hide it.
    assert out["shown"] is True and out["top"] == out["top_after"], out
    assert out["own_hide_button"] == 1, out


async def test_an_automatic_key_is_one_quiet_line_that_can_be_hidden(auto_key: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(auto_key))
    assert out["role"] == "status" and out["height"] <= 40, out
    assert out["fix_href"] == "/settings?tab=master", out
    assert out["hidden_on_the_next_page"] is True and out["back_after_a_week"] is True, out
