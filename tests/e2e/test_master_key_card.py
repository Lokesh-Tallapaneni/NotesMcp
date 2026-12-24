"""Settings, Master key says where the key comes from in words; Rotate reads as what it does."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _card(page: Any, server: Server, source: str) -> dict[str, Any]:
    page.unroute("**/api/v1/settings/master-key")
    body = {"source": source, "path": "" if source == "env" else "/data/master.key"}
    page.route(
        "**/api/v1/settings/master-key",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(body)
        ),
    )
    page.goto(f"{server.base_url}/settings?tab=master")
    card = page.locator("#pane .panel").first
    expect(card).to_be_visible()
    # The form opens on request, and Cancel puts it away with nothing left typed.
    change = page.get_by_role("button", name="Change key…")
    if change.count():
        change.click()
    rotate = page.locator("#pane button[type=submit]")
    return {
        "text": card.inner_text(),
        "mono": card.locator(".mono").all_inner_texts(),
        "inputs": page.locator("#pane input").count(),
        "rotate": rotate.inner_text() if rotate.count() else None,
        "danger": rotate.evaluate("(b) => b.classList.contains('danger')")
        if rotate.count()
        else None,
    }


def _flow(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "appearance")
        out = {s: _card(page, server, s) for s in ("env", "file", "auto")}
        browser.close()
    return out


async def test_the_master_key_card_speaks_plainly(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    for card in out.values():
        assert "Source:" not in card["text"], card
    env = out["env"]
    assert "NOTESMCP_MASTER_KEY" in env["mono"] and "Read from" in env["text"]
    # The variable wins at every start, so a rotation here would be refused: nothing to fill in.
    assert env["inputs"] == 0 and env["rotate"] is None
    for source in ("file", "auto"):
        card = out[source]
        assert "/data/master.key" in card["mono"], card
        assert card["rotate"] == "Change key and sign everyone out" and card["danger"] is True
