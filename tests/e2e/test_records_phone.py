# ruff: noqa: F811
"""The record pages fit a phone: nothing makes the page scroll sideways at 390 px."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from tests.e2e.test_records_ui import World, _browse, world  # noqa: F401

pytestmark = pytest.mark.e2e


def _phone_width(world: World) -> dict[str, int]:
    def go(page: Any) -> dict[str, int]:
        page.set_viewport_size({"width": 390, "height": 800})
        wide: dict[str, int] = {}
        paths = [
            "/records",
            f"/records/{world.project}/Job",
            f"/records/{world.project}/Job/schema",
            f"/record/{world.ids['job']}",
        ]
        for path in paths:
            page.goto(f"{world.base_url}{path}")
            page.wait_for_selector("#records-body table, #records-body .empty, #schema-form")
            wide[path] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        return wide

    return _browse(world, go)


async def test_the_record_pages_do_not_scroll_sideways_on_a_phone(world: World) -> None:
    overflow = await asyncio.to_thread(_phone_width, world)
    assert {path: px for path, px in overflow.items() if px > 0} == {}
