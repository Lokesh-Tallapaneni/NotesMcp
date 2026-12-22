"""A verified update in the browser: the sidebar says so; Install hands over to the installer."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.databases import make_cache

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from notesmcp.aggregator.build import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.web.test_update_routes import _Channel, _ready  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
async def ready_update(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, config_toml: None
) -> AsyncIterator[tuple[str, _Channel]]:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=PASSPHRASE)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    channel = _Channel(found=_ready(), current=_ready())
    svc.updates = channel
    app = create_app(service=svc)
    app.state.desktop_uninstall = channel.uninstalls.append
    for title in ("Pay rent", "Call Sam", "Buy milk"):
        await svc.add_item(title=title, is_task=True)
    async with LiveServer(app) as live:
        yield f"http://{live.authority}", channel
    await cache.close()


def _walk(base: str, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 800}).new_page()
        page.goto(f"{base}/settings/login?next=/tasks")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/tasks")
        page.wait_for_load_state("networkidle")
        chip = page.locator("#update-chip")
        out["in_sidebar"] = page.locator("#side #update-chip").count()
        out["title_top"] = page.locator("main h1").first.bounding_box()["y"]
        if width < 840:
            closed = chip.bounding_box()
            out["hidden_until_menu"] = closed is None or closed["x"] + closed["width"] <= 0
            page.locator("#tab-menu").click()
        chip.wait_for(state="visible")
        page.wait_for_function(  # the phone menu slides in
            "() => document.getElementById('update-chip').getBoundingClientRect().left >= 0"
        )
        out["text"] = chip.inner_text()
        box = chip.bounding_box()
        out["fits"] = box["x"] >= 0 and box["x"] + box["width"] <= width
        chip.get_by_role("button", name="Install").click()
        chip.filter(has_text="Installing 1.3.0").wait_for()
        out["installing"] = chip.inner_text()
        page.wait_for_load_state("load")
        browser.close()
    return out


def _title_top_without_update(base: str, width: int) -> float:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 800}).new_page()
        page.goto(f"{base}/tasks")
        page.wait_for_load_state("networkidle")
        top = float(page.locator("main h1").first.bounding_box()["y"])
        browser.close()
    return top


@pytest.mark.parametrize("width", [1280, 390])
async def test_a_ready_update_sits_in_the_sidebar_and_installs(
    ready_update: tuple[str, _Channel], width: int
) -> None:
    base, channel = ready_update
    out = await asyncio.to_thread(_in_browser_thread, lambda: _walk(base, width))
    assert out["in_sidebar"] == 1
    assert out["text"].replace("\n", " ") == "Update 1.3.0 ready Install"
    assert out["fits"]
    assert out["installing"].startswith("Installing 1.3.0")
    if width < 840:
        assert out["hidden_until_menu"], "on a phone the sidebar is Menu"
    for _ in range(40):
        if channel.applied:
            break
        await asyncio.sleep(0.05)
    assert channel.applied == ["1.3.0"]


async def test_the_chip_never_moves_the_title(ready_update: tuple[str, _Channel]) -> None:
    base, _channel = ready_update
    with_chip = await asyncio.to_thread(_in_browser_thread, lambda: _walk(base, 1280))
    ready_update[1].current = ready_update[1].current.__class__(current="1.2.0")
    without = await asyncio.to_thread(
        _in_browser_thread, lambda: _title_top_without_update(base, 1280)
    )
    assert with_chip["title_top"] == without


def _settings_data(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/settings/login?next=/settings?tab=data")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        panel = page.locator("#updates-panel")
        panel.get_by_role("button", name="Install and restart").wait_for()
        out["updates"] = panel.inner_text()
        uninstall = page.locator("#uninstall-panel")
        uninstall.get_by_label("Also delete my notes and settings").check()
        uninstall.get_by_role("button", name="Uninstall NotesMCP").click()
        dialog = page.locator("#uninstall-dialog")
        dialog.get_by_role("heading").wait_for()
        out["title"] = dialog.get_by_role("heading").inner_text()
        out["folders"] = dialog.locator(".uninstall-folders li").all_inner_texts()
        out["dialog_fits"] = page.evaluate(
            "() => { const d = document.querySelector('#uninstall-dialog');"
            " return d.scrollWidth <= d.clientWidth; }"
        )
        go = dialog.get_by_role("button", name="Uninstall and delete")
        out["enabled_before"] = go.is_enabled()
        dialog.locator("#uninstall-type").fill("4")
        out["enabled_wrong"] = go.is_enabled()
        dialog.locator("#uninstall-type").fill("3")
        out["enabled_right"] = go.is_enabled()
        go.click()
        uninstall.filter(has_text="Uninstalling. NotesMCP closes now.").wait_for()
        browser.close()
    return out


async def test_settings_data_offers_the_update_and_a_typed_count_uninstall(
    ready_update: tuple[str, _Channel], tmp_path: Path
) -> None:
    base, channel = ready_update
    out = await asyncio.to_thread(_in_browser_thread, lambda: _settings_data(base))
    assert "Version 1.2.0." in out["updates"] and "Version 1.3.0 is ready." in out["updates"]
    assert out["title"] == "Uninstall NotesMCP and delete 3 local items for good?"
    # The data folder, then the config folder (this test's tmp_path); a long path wraps.
    assert len(out["folders"]) == 2 and out["folders"][1] == str(tmp_path)
    assert out["dialog_fits"] is True
    assert (out["enabled_before"], out["enabled_wrong"], out["enabled_right"]) == (
        False,
        False,
        True,
    )
    for _ in range(40):
        if channel.uninstalls:
            break
        await asyncio.sleep(0.05)
    assert channel.uninstalls == [True]
