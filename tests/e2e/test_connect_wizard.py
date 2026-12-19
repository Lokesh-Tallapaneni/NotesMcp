"""The four-step connect wizard in a real browser: choose, sign in, check, first sync."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest

from tests.databases import make_cache

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.aggregator.build import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.providers.contract import HealthCheck, SyncResult  # noqa: E402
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
    cache = make_cache(":memory:")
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
            out["next"] = page.locator("#list .panel .hstack a").evaluate_all(
                "els => els.map(a => [a.textContent, a.getAttribute('href'), a.className])"
            )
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
    # The items are the next step; Sources is the quiet one.
    assert out["next"] == [
        ["See your items", "/search?q=source%3Atodoist", "btn primary"],
        ["Go to Sources", "/sources", "btn quiet"],
    ]
    assert unlocked.saved and unlocked.saved[0][0] == "todoist"


def _refresh_while_signing_in(server: Server) -> dict[str, object]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        page.locator("[data-pick=todoist]").click()
        box = page.locator("#connect-form input[name]").first
        box.fill("typed before switching tabs")
        # What a live refresh does on a timer tick, a server change or a return to the tab.
        page.evaluate("document.dispatchEvent(new Event('nm:changed'))")
        page.wait_for_timeout(800)
        out = {"value": box.input_value(), "form": page.locator("#connect-form").count()}
        page.get_by_role("button", name="Back").click()
        page.locator("[data-pick=todoist]").wait_for()
        out["back_to_choose"] = True
        browser.close()
    return out


async def test_a_live_refresh_keeps_what_was_typed_in_the_sign_in_form(unlocked: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _refresh_while_signing_in(unlocked))
    assert out == {"value": "typed before switching tabs", "form": 1, "back_to_choose": True}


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
    assert [a[0] for a in out["next"]] == ["See what has arrived", "Go to Sources"]  # type: ignore[union-attr]


def _locked_deep_link(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings/connect%3Fsource%3Dtodoist")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.wait_for_url("**/settings/connect?source=todoist")
        expect(page.locator("#locked-note")).to_be_visible()
        out = {"form": page.locator("#connect-form").count()}
        browser.close()
    return out


async def test_a_reconnect_link_while_locked_explains_the_lock(locked: Server) -> None:
    # The sign-in form it used to show was always refused while the store is locked.
    out = await asyncio.to_thread(_in_browser_thread, lambda: _locked_deep_link(locked))
    assert out["form"] == 0


def _welcome_with(server: Server, status: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/welcome")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.route(
            "**/api/v1/agents",
            lambda route: route.fulfill(status=status, content_type="application/json", body="{}"),
        )
        page.keyboard.press("Enter")
        page.wait_for_url("**/welcome")
        page.wait_for_load_state("networkidle")
        out = {
            # A failed load is said where the list would be, with Retry.
            "error": " ".join(page.locator("#list .load-failed").all_inner_texts()),
            "steps": page.locator("#list .row .title").all_inner_texts(),
        }
        browser.close()
    return out


@pytest.mark.parametrize(("status", "shown"), [(403, False), (500, True)])
async def test_welcome_counts_only_a_refused_agent_list_as_empty(
    unlocked: Server, status: int, shown: bool
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _welcome_with(unlocked, status))
    assert bool(out["error"]) is shown
    # A list it may not read is empty, so the checklist still draws; a failure is said instead.
    assert any("Connect an agent" in s for s in out["steps"]) is not shown
