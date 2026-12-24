# ruff: noqa: E501
"""Settings, Sources, lists each source as one closed row and opens one credential form at a time."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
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
from notesmcp.providers.contract import HealthCheck  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE, Server  # noqa: E402
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
async def three_sources(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Server]:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key="test-master-key")
    sources = await build_sources(
        names=["local", "todoist", "github", "notion"],
        cache=cache,
        settings=settings,
        credential_store=store,
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)

    async def fake_trial(
        name: str, creds: dict[str, Any], *, cache: Any, settings: object
    ) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=42, exc_class=None)

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", fake_trial)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    async with LiveServer(create_app(service=svc)) as server:
        yield Server(base_url=f"http://{server.authority}", saved=[])


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "sources")
        cards = page.locator("#pane details[data-source-card]")
        expect(cards).to_have_count(3)
        out["local_card"] = page.locator("#pane", has_text="No credentials needed").count()
        out["open_fields"] = page.locator("#pane input:visible").count()
        out["pane_height"] = page.locator("#pane").evaluate(
            "(el) => el.getBoundingClientRect().height"
        )
        out["states"] = [c.locator("summary").inner_text() for c in cards.all()]
        todoist = page.locator("details[data-source-card=todoist]")
        todoist.locator("summary").click()
        expect(todoist.locator("input[name=token]")).to_be_visible()
        out["todoist_help"] = todoist.locator("form").inner_text()
        page.locator("details[data-source-card=github] summary").click()
        expect(page.locator("details[data-source-card=github] form")).to_be_visible()
        out["todoist_open_after_github"] = todoist.evaluate("(d) => d.open")
        todoist.locator("summary").click()
        for box in todoist.locator("input[name]:not([disabled])").all():
            box.fill("good")
        todoist.get_by_role("button", name="Test and save").click()
        expect(page.locator(".toast", has_text="Connected: Todoist")).to_be_visible()
        expect(todoist.locator("summary")).to_contain_text("Saved")
        out["todoist_act"] = todoist.locator(".src-cred-act").inner_text()
        out["todoist_open_after_save"] = todoist.evaluate("(d) => d.open")
        browser.close()
    return out


async def test_sources_tab_opens_one_credential_form_at_a_time(three_sources: Server) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(three_sources))
    assert out["local_card"] == 0
    assert out["open_fields"] == 0
    assert out["pane_height"] < 450
    assert all(s.endswith("Set up") for s in out["states"]), out["states"]
    assert "not set" not in out["todoist_help"]
    assert out["todoist_open_after_github"] is False
    assert out["todoist_open_after_save"] is False and out["todoist_act"] == "Edit"
