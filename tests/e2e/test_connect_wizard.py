"""The four-step connect wizard in a real browser: choose, sign in, check, first sync."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from notesmcp.aggregator.provider import HealthCheck, SyncResult  # noqa: E402
from notesmcp.aggregator.registry import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.cache.unified import UnifiedCache  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

PASSPHRASE = "test-master-key"


def _sign_in(page: Any, server: Any) -> None:
    page.goto(f"{server.base_url}/settings/login?next=/settings/connect")
    page.fill("input[name=passphrase]", PASSPHRASE)
    page.keyboard.press("Enter")


@dataclass
class Server:
    base_url: str
    saved: list[tuple[str, dict[str, Any]]]


async def _service(master_key: str | None) -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=master_key)
    sources = await build_sources(
        names=["local", "todoist"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


@pytest.fixture
async def unlocked(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Server]:
    sync_outcome = getattr(request, "param", "ok")
    svc = await _service("test-master-key")
    saved: list[tuple[str, dict[str, Any]]] = []

    async def fake_trial(
        name: str, creds: dict[str, Any], *, cache: Any, settings: object
    ) -> HealthCheck:
        saved.append((name, creds))
        if creds.get("token") == "bad":
            return HealthCheck(healthy=False, latency_ms=0, exc_class="AuthError")
        return HealthCheck(healthy=True, latency_ms=42, exc_class=None)

    async def fake_sync(name: str) -> SyncResult:
        return SyncResult(items_upserted=7, items_deleted=0, duration_ms=5, outcome=sync_outcome)

    async def fake_rebuild(name: str) -> None:
        return None

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", fake_trial)
    monkeypatch.setattr(svc, "sync_source", fake_sync)
    monkeypatch.setattr(svc, "rebuild_source", fake_rebuild)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    async with LiveServer(create_app(service=svc)) as server:
        yield Server(base_url=f"http://{server.authority}", saved=saved)


@pytest.fixture
async def locked(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Server]:
    svc = await _service(None)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    async with LiveServer(create_app(service=svc)) as server:
        yield Server(base_url=f"http://{server.authority}", saved=[])


def _walk(server: Server, token: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        page.locator(".stepper").wait_for()
        out["steps"] = page.locator(".stepper li").all_inner_texts()
        out["now_1"] = page.locator(".stepper li.now").inner_text()
        page.locator("[data-pick=todoist]").click()
        page.get_by_role("heading", name="Sign in to Todoist").wait_for()
        out["now_2"] = page.locator(".stepper li.now").inner_text()
        out["done_2"] = page.locator(".stepper li.done").count()
        for box in page.locator("#connect-form input[name]").all():
            box.fill(token if box.get_attribute("name") == "token" else "filled")
        page.get_by_role("button", name="Test connection").click()
        try:
            page.get_by_text("Connected to Todoist").wait_for(timeout=4000)
            out["checked"] = True
            out["latency"] = page.locator(".panel .meta").first.inner_text()
            page.get_by_role("button", name="Run first sync").click()
            page.locator("#list b", has_text="First sync").wait_for()
            out["title"] = page.locator("#list b").last.inner_text()
            out["synced"] = page.locator("#list .panel .meta").last.inner_text()
        except sync_api.TimeoutError:
            out["checked"] = False
            out["error"] = page.locator("#err").inner_text()
            out["button"] = page.get_by_role("button", name="Test connection").count() == 1
        browser.close()
    return out


async def test_the_wizard_walks_choose_sign_in_check_and_first_sync(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _walk(unlocked, "good-token"))
    assert [s.split("\n")[-1] for s in out["steps"]] == ["Choose", "Sign in", "Check", "First sync"]  # type: ignore[union-attr]
    assert out["now_1"].endswith("Choose") and out["now_2"].endswith("Sign in")  # type: ignore[union-attr]
    assert out["done_2"] == 1 and out["checked"] is True, out
    assert "42 ms" in str(out["latency"]) and out["title"] == "First sync finished"
    assert "7 items pulled in" in str(out["synced"])
    assert unlocked.saved and unlocked.saved[0][0] == "todoist"


async def test_bad_credentials_stay_on_sign_in_with_an_error(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _walk(unlocked, "bad"))
    assert out["checked"] is False
    assert "did not accept these credentials" in str(out["error"]) and out["button"] is True


def _locked_view(server: Server) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        page.get_by_text("Your source credentials are locked").wait_for()
        text = page.locator("#locked-note").inner_text()
        has_connect = page.locator("[data-pick]").count()
        browser.close()
    return f"{text}|{has_connect}"


async def test_a_locked_credential_store_offers_no_connect_buttons(locked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _locked_view(locked))
    assert "Your source credentials are locked" in out and out.endswith("|0")


@pytest.mark.parametrize("unlocked", ["running"], indirect=True)
async def test_a_slow_first_sync_is_reported_as_running_not_failed(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _walk(unlocked, "good-token"))
    assert out["title"] == "First sync is running"
    assert "continues in the background" in str(out["synced"])
