# ruff: noqa: F811, E501
"""An open records page shows what an agent writes, without a reload, unless the person is busy (WEB-204)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_records_ui import World, _browse, world  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HEADERS = {"X-Requested-With": "NotesMCP", "Content-Type": "application/json"}


def _rename(page: Any, world: World, record_id: str, name: str) -> None:
    # The same route an agent's write_record tool calls.
    answer = page.request.post(
        f"{world.base_url}/api/v1/records",
        headers=HEADERS,
        data={
            "project_id": world.project,
            "type_name": "Company",
            "record_id": record_id,
            "values": {"name": name},
        },
    )
    assert answer.ok, answer.text()


def _live(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Company?q=Stripe")
        table = page.locator("#records-body")
        expect(table.get_by_text("Stripe", exact=True)).to_be_visible()
        page.wait_for_timeout(1500)  # the live stream is open
        _rename(page, world, world.ids["stripe"], "Stripe Payments")
        expect(table.get_by_text("Stripe Payments")).to_be_visible(timeout=5000)
        out["table"] = True
        # While a dialog is open the rows stay as they are, so nothing moves under the person.
        page.get_by_role("button", name="New record").click()
        page.get_by_role("dialog").wait_for()
        _rename(page, world, world.ids["stripe"], "Stripe Atlas")
        page.wait_for_timeout(1500)
        out["held"] = table.get_by_text("Stripe Payments").count()
        page.goto(f"{world.base_url}/record/{world.ids['google']}")
        expect(page.locator("#records-title")).to_have_text("Google")
        page.wait_for_timeout(1500)
        _rename(page, world, world.ids["google"], "Alphabet")
        expect(page.locator("#records-title")).to_have_text("Alphabet", timeout=5000)
        out["record"] = True
        return out

    return _browse(world, go)


async def test_an_open_records_page_shows_an_agents_write(world: World) -> None:
    out = await asyncio.to_thread(_live, world)
    assert out == {"table": True, "held": 1, "record": True}, out
