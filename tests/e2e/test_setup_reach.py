"""First run in the browser: the password, then where NotesMCP can be reached from, then an AI
tool, one step at a time on a focused screen with a step counter and one primary button."""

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
from notesmcp.cache.unified import UnifiedCache  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.services import connect_phone  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e
PASSWORD = "a long enough password"


@pytest.fixture
async def first_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, config_toml: None
) -> AsyncIterator[tuple[str, str]]:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)

    async def addresses() -> list[str]:
        return ["192.168.1.20"]

    monkeypatch.setattr(connect_phone, "local_addresses", addresses)
    app, cache = await _app()
    async with LiveServer(app) as live:
        yield f"http://{live.authority}", str(app.state.setup_token)
    await cache.close()


async def _app() -> tuple[Any, UnifiedCache]:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=PASSPHRASE)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    return create_app(service=svc), cache


@pytest.fixture
async def own_domain_down(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, config_toml: None
) -> AsyncIterator[str]:
    """Internet mode through an own domain whose HTTPS (Caddy) is not running."""
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)
    for name, value in (
        ("NOTESMCP_ACCESS_MODE", "internet"),
        ("NOTESMCP_INTERNET_VIA", "domain"),
        ("NOTESMCP_PUBLIC_URL", "https://notes.example.com"),
    ):
        monkeypatch.setenv(name, value)
    app, cache = await _app()
    app.state.https_problem = (
        "HTTPS for notes.example.com is not running: listen tcp :443: bind: address already in use"
    )
    async with LiveServer(app) as live:
        yield f"http://{live.authority}"
    await cache.close()


def _access(base: str, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{base}/settings/login")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.click("button[type=submit]")
        page.wait_for_url(lambda url: "/settings/login" not in url)
        page.goto(f"{base}/settings?tab=network")
        alert = page.wait_for_selector("[data-https-problem]")
        out = {
            "text": alert.inner_text(),
            "role": alert.get_attribute("role"),
            "overflow": page.evaluate(
                "() => document.documentElement.scrollWidth > window.innerWidth"
            ),
        }
        browser.close()
        return out


def _first_steps(page: Any, base: str, token: str) -> Any:
    """Set the first password and land on the steps that follow it."""
    page.goto(f"{base}/setup?token={token}")
    page.fill("#password", PASSWORD)
    page.fill("#confirm", PASSWORD)
    page.get_by_role("button", name="Set password and continue").click()
    page.wait_for_url("**/settings/next-steps")
    steps = page.locator("[data-reach-first]")
    steps.get_by_role("button", name="Continue").wait_for()
    return steps


def _current_step(page: Any) -> str:
    return str(page.locator(".setup-steps [aria-current=step]").inner_text())


def _done_without_save(base: str, token: str, choose: str, url: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        steps = _first_steps(page, base, token)
        steps.get_by_label(choose).check()
        if url is not None:
            steps.locator("#reach-url").fill(url)
        steps.get_by_role("button", name="Continue").click()
        if url is None:
            page.locator(".toast-stack", has_text="Saved: My home network").wait_for()
            out["phone"] = steps.locator("[data-reach-out]").inner_text()
            out["step_after_save"] = _current_step(page)
            steps.get_by_role("button", name="Continue").click()
            steps.get_by_role("button", name="Finish").click()
            page.wait_for_url("**/welcome")
        else:
            steps.locator("[data-reach-error]").filter(has_text="https").wait_for()
            out["error"] = steps.locator("[data-reach-error]").inner_text()
            out["done_enabled"] = steps.get_by_role("button", name="Continue").is_enabled()
            out["focused"] = page.evaluate("document.activeElement && document.activeElement.id")
            out["step_after_save"] = _current_step(page)
        out["url"] = page.url
        browser.close()
    return out


def _walk(base: str, token: str, width: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        steps = _first_steps(page, base, token)
        # A focused screen: no app sidebar, a step counter, and one primary button per step.
        out["sidebar"] = page.locator("#side").count()
        out["counter"] = page.locator(".setup-steps li").all_inner_texts()
        out["step_two"] = _current_step(page)
        out["primaries"] = page.locator(".btn.primary:visible").count()
        out["question"] = steps.locator("h2").first.inner_text()
        out["default"] = steps.locator("input[name=mode]:checked").get_attribute("value")
        steps.get_by_label("The internet").check()
        steps.locator("#reach-url").fill("http://notes.example.com")
        steps.get_by_role("button", name="Continue").click()
        error = steps.locator("[data-reach-error]")
        error.filter(has_text="https").wait_for()
        out["https_error"] = error.inner_text()
        steps.get_by_text("My home network").click()
        steps.get_by_role("button", name="Continue").click()
        page.locator(".toast-stack", has_text="Saved: My home network").wait_for()
        out["phone"] = steps.locator("[data-reach-out]").inner_text()
        out["qr"] = steps.locator("[data-reach-out] svg").count()
        out["sign_in_offered"] = steps.locator("[data-sign-in]").count()
        steps.get_by_role("button", name="Continue").click()
        out["step_three"] = _current_step(page)
        out["focus_on_step"] = page.evaluate("document.activeElement.tagName")
        steps.get_by_role("button", name="Back").click()
        out["back_to"] = _current_step(page)
        out["kept_choice"] = steps.locator("input[name=mode]:checked").get_attribute("value")
        steps.get_by_role("button", name="Continue").click()
        where = steps.get_by_role("group", name="Where is the tool?")
        out["where_fits"] = where.evaluate(
            "(g) => g.getBoundingClientRect().right"
            " <= g.closest('[data-setup-step]').getBoundingClientRect().right + 1"
        )
        steps.get_by_role("button", name="Claude Code").click()
        out["local_text"] = steps.locator("[data-ai-text]").inner_text()
        steps.get_by_role("button", name="Another computer").click()
        steps.get_by_role("button", name="Make a key for Claude Code").wait_for()
        steps.get_by_label("Apply its changes without review").check()
        steps.get_by_role("button", name="Cursor").click()
        steps.get_by_role("button", name="Make a key for Cursor").click()
        steps.locator("[data-ai-out]").filter(has_text="Bearer").wait_for()
        out["remote"] = steps.locator("[data-ai-out]").inner_text()
        out["overflow"] = page.evaluate(
            "document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        out["primaries_three"] = page.locator(".btn.primary:visible").count()
        steps.get_by_role("button", name="Finish").click()
        page.wait_for_url("**/welcome")
        browser.close()
    return out


@pytest.mark.parametrize("width", [1280, 390, 320])
async def test_first_run_reaches_the_home_network_and_connects_a_tool(
    first_run: tuple[str, str], tmp_path: Path, width: int
) -> None:
    base, token = first_run
    out = await asyncio.to_thread(_in_browser_thread, lambda: _walk(base, token, width))
    assert out["sidebar"] == 0, out
    assert out["counter"] == ["Sign-in", "Network access", "AI tools"], out
    assert out["step_two"] == "Network access" and out["primaries"] == 1, out
    assert out["question"] == "Where can NotesMCP be reached from?", out
    assert out["step_three"] == "AI tools" and out["focus_on_step"] == "H2", out
    assert out["back_to"] == "Network access" and out["kept_choice"] == "home", out
    assert out["primaries_three"] == 1, out
    assert out["default"] == "local"
    assert "must be an https address" in out["https_error"]
    assert "In the NotesMCP app, open Connect and tap Scan" in out["phone"]
    assert "http://192.168.1.20:" in out["phone"] and out["qr"] == 1
    assert "Stop NotesMCP and start it again to use this." in out["phone"]
    assert out["sign_in_offered"] == 0, "start at sign-in belongs to the desktop app"
    assert out["local_text"].startswith(
        "claude mcp add --transport http notesmcp http://127.0.0.1:"
    )
    assert "Bearer" not in out["local_text"]
    assert "Bearer nmcp_" in out["remote"] and "apply directly" in out["remote"]
    assert out["overflow"] is False and out["where_fits"] is True
    saved = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert 'web_host = "0.0.0.0"' in saved and 'access_mode = "home"' in saved


@pytest.mark.parametrize("width", [1280, 390])
async def test_settings_says_plainly_when_https_is_not_running(
    own_domain_down: str, width: int
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _access(own_domain_down, width))
    assert out["role"] == "alert"
    assert out["text"] == (
        "HTTPS for notes.example.com is not running: listen tcp :443: bind: address already in use"
    )
    assert out["overflow"] is False


async def test_continue_saves_the_reach_choice_and_shows_the_phone_code_before_moving_on(
    first_run: tuple[str, str], tmp_path: Path
) -> None:
    base, token = first_run
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _done_without_save(base, token, "My home network", None)
    )
    saved = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert 'access_mode = "home"' in saved
    assert "In the NotesMCP app, open Connect and tap Scan" in out["phone"]
    assert out["step_after_save"] == "Network access", "the code shows before moving on"
    assert out["url"].endswith("/welcome")


async def test_continue_with_a_choice_that_cannot_be_saved_stays_and_says_why(
    first_run: tuple[str, str], tmp_path: Path
) -> None:
    base, token = first_run
    out = await asyncio.to_thread(
        _in_browser_thread,
        lambda: _done_without_save(base, token, "The internet", "http://notes.example.com"),
    )
    assert "must be an https address" in out["error"]
    assert out["url"].endswith("/settings/next-steps")
    assert out["step_after_save"] == "Network access"
    assert out["done_enabled"] is True
    assert out["focused"] == "reach-url"
    config = tmp_path / "config.toml"
    assert not config.exists() or "access_mode" not in config.read_text(encoding="utf-8")
