"""The API key form and table show their values in sentence case, as the Expires choice does."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _flow(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "keys")
        page.get_by_role("button", name="New key").click()
        scope = page.locator("#mint-form input[name=scope]")
        out: dict[str, Any] = {
            "scopes": page.locator("#mint-scope label b").all_inner_texts(),
            "values": [o.get_attribute("value") for o in scope.all()],
            "default": page.locator("#mint-form input[name=scope]:checked").get_attribute("value"),
        }
        page.fill("#mint-form input[name=label]", "laptop")
        page.get_by_role("button", name="Create key").click()
        row = page.locator("#pane tbody tr", has_text="laptop")
        expect(row).to_be_visible()
        out["cells"] = [c.inner_text().strip() for c in row.locator("td").all()][1:5]
        browser.close()
    return out


async def test_key_values_are_in_sentence_case(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(unlocked))
    assert out["scopes"] == ["Read only", "Read and change", "Everything"]
    assert out["values"] == ["read", "write", "admin"] and out["default"] == "write"
    # May do, Kind, Last used, Expires (the last two carry a label for the stacked phone layout).
    assert out["cells"][0] == "Read and change" and out["cells"][1] == "AI tool", out
    assert out["cells"][2].endswith("Never") and out["cells"][3].endswith("Never"), out
