# ruff: noqa: E501, F811
"""Search groups count like their tabs, and Records is drawn like the other groups (review NOTES-20)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef  # noqa: E402
from notesmcp.services import record_types, records  # noqa: E402
from tests.e2e.test_records_ui import World, _browse, world  # noqa: E402, F401

pytestmark = pytest.mark.e2e

DEAL = RecordTypeDef(
    name="review_deal", purpose="deals", fields=(FieldDef("name", FieldKind.TEXT, required=True),)
)


def _groups(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        page.goto(f"{world.base_url}/search?q=Backend")
        group = page.locator('[data-section="records"]')
        expect(group).to_be_visible()
        return {
            "notes_tab": page.locator('[data-search-in="notes"] .count').inner_text(),
            "notes_heading": page.locator("h2", has_text="Notes").locator(".meta").inner_text(),
            "records_boxed": group.evaluate("e => e.classList.contains('panel')"),
            "records_rows": group.locator(".row").all_inner_texts(),
            "records_marks": group.locator(".row .title mark").count(),
        }

    return _browse(world, go)


async def test_search_groups_count_like_their_tabs_and_records_look_like_the_rest(
    world: World,
) -> None:
    await record_types.define_type(world.svc, world.project, DEAL, author="seed")
    await records.write_record(
        world.svc,
        world.project,
        "review_deal",
        {"name": "Backend deal"},
        upsert=False,
        author="seed",
    )
    for title in ("Backend runbook", "Backend on-call notes"):
        await world.svc.add_item(title=title, is_task=False)
    out = await asyncio.to_thread(_groups, world)
    assert out["notes_tab"] == out["notes_heading"] == "2"
    assert out["records_boxed"] is False
    assert any("Review deal" in r for r in out["records_rows"]), out["records_rows"]
    assert not any("review_deal" in r for r in out["records_rows"])
    assert out["records_marks"] == len(out["records_rows"])
