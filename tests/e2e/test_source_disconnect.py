# ruff: noqa: E501
"""C30: a connected source has a ⋯ menu with Edit sign-in and Disconnect, which asks first and names the items."""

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
async def todoist(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[Server, AggregatorService]]:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    for n in (1, 2):
        await cache.upsert_item(
            id=f"t{n}", source="todoist", external_id=f"x{n}", title=f"Synced {n}", is_task=True
        )
    settings = Settings()
    store = CredentialStore(cache=cache, master_key="test-master-key")
    sources = await build_sources(
        names=["local", "todoist"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)

    async def fake_trial(
        name: str, creds: dict[str, Any], *, cache: Any, settings: object
    ) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=42, exc_class=None)

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", fake_trial)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    async with LiveServer(create_app(service=svc)) as server:
        yield Server(base_url=f"http://{server.authority}", saved=[]), svc


def _flow(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "sources")
        page.evaluate(
            "NM.server.settings.connectSource('todoist', { token: 'test-token', user_id: '12345' })"
        )
        page.goto(f"{server.base_url}/sources")
        more = page.get_by_role("button", name="Actions for Todoist")
        more.click()
        out["menu"] = page.get_by_role("menu").get_by_role("menuitem").all_inner_texts()
        page.get_by_role("menuitem", name="Edit sign-in").click()
        page.wait_for_url("**/settings/connect?source=todoist")
        expect(page.get_by_role("heading", name="Sign in to Todoist")).to_be_visible()
        page.goto(f"{server.base_url}/sources")
        page.get_by_role("button", name="Actions for Todoist").click()
        page.get_by_role("menuitem", name="Disconnect…").click()
        dialog = page.get_by_role("dialog", name="Disconnect Todoist?")
        expect(dialog).to_be_visible()
        out["dialog"] = dialog.inner_text()
        dialog.get_by_label("Also delete these 2 items from NotesMCP").check()
        out["purge_label"] = dialog.locator("[data-disconnect-go]").inner_text()
        dialog.get_by_label("Also delete these 2 items from NotesMCP").uncheck()
        out["keep_label"] = dialog.locator("[data-disconnect-go]").inner_text()
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_be_hidden()
        page.get_by_role("button", name="Actions for Todoist").click()
        page.get_by_role("menuitem", name="Disconnect…").click()
        page.get_by_role("dialog", name="Disconnect Todoist?").get_by_role(
            "button", name="Disconnect"
        ).click()
        expect(page.locator(".toast.show", has_text="Disconnected: Todoist")).to_be_visible()
        expect(page.get_by_role("button", name="Actions for Todoist")).to_have_count(0)
        out["row"] = page.locator("tr", has_text="Todoist").inner_text()
        # Settings, Sources: the same Disconnect sits beside the card's Test and save.
        page.evaluate(
            "NM.server.settings.connectSource('todoist', { token: 'test-token', user_id: '12345' })"
        )
        page.goto(f"{server.base_url}/settings?tab=sources")
        page.locator("details[data-source-card=todoist] summary").click()
        page.locator("details[data-source-card=todoist]").get_by_role(
            "button", name="Disconnect…"
        ).click()
        expect(page.get_by_role("dialog", name="Disconnect Todoist?")).to_be_visible()
        browser.close()
    return out


async def test_a_connected_source_can_be_edited_and_disconnected(
    todoist: tuple[Server, AggregatorService],
) -> None:
    server, svc = todoist
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(server))
    assert out["menu"] == ["Edit sign-in", "Disconnect…"]
    assert "stops syncing Todoist and forgets its sign-in" in out["dialog"]
    assert "The 2 items already here stay" in out["dialog"]
    assert out["purge_label"] == "Disconnect and delete 2 items"
    assert out["keep_label"] == "Disconnect"
    assert "Not connected" in out["row"] or "Finish setup" in out["row"] or "Connect" in out["row"]
    assert await svc.cache.count_items(source="todoist") == 2, "items stay unless you ask"


def _late_answer(server: Server, ok: bool) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "sources")
        held: list[Any] = []
        page.route("**/settings/sources/todoist**", lambda route: held.append(route))
        page.evaluate(
            "() => { window.first = NM.disconnectSource({ name: 'todoist', items: 0 }); }"
        )
        page.locator("[data-disconnect-go]").click()
        page.wait_for_function("() => document.querySelector('[data-disconnect-go]').disabled")
        assert len(held) == 1
        page.locator("[data-disconnect-cancel]").click()
        page.evaluate("() => { window.second = NM.disconnectSource({ name: 'local', items: 0 }); }")
        expect(page.locator("#disconnect-h")).to_contain_text("Local")
        if ok:
            held[0].fulfill(status=200, content_type="application/json", body="{}")
        else:
            held[0].fulfill(
                status=500, content_type="application/json", body='{"detail": "Database is locked"}'
            )
        page.wait_for_timeout(300)
        out = {
            "open": page.locator("#disconnect-dialog").evaluate("d => d.open"),
            "error": page.locator("[data-disconnect-err]").inner_text(),
            "toasts": page.locator(".toast").all_inner_texts(),
        }
        browser.close()
    return out


@pytest.mark.parametrize("ok", [True, False])
async def test_a_cancelled_disconnect_that_answers_late_leaves_the_next_dialog_alone(
    todoist: tuple[Server, AggregatorService], ok: bool
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _late_answer(todoist[0], ok))
    assert out["open"] is True and out["error"] == "", out
    said = " ".join(out["toasts"])
    assert ("Disconnected: Todoist" in said) is ok and ("Todoist" in said), out
