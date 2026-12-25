"""Rows show only what differs from the default: no "No date", no bare dash, no "0" refs."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

expect = sync_api.expect

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef  # noqa: E402
from notesmcp.services import record_types, records  # noqa: E402
from tests.e2e.test_records_ui import World, world  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _rows(world: World, project_id: str) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{world.base_url}/search?q=Undated")
        rows = page.locator("#main .row", has_text="Undated chore")
        expect(rows.first).to_be_visible()
        out["search"] = " / ".join(rows.all_inner_texts())
        page.goto(f"{world.base_url}/projects/{project_id}")
        row = page.locator("#tasks .row", has_text="Undated chore").first
        expect(row).to_be_visible()
        out["project"] = row.inner_text()
        page.goto(f"{world.base_url}/records/{world.project}/Deal")
        cells = {}
        for title in ("Solo deal", "Shared deal"):
            tr = page.locator("#records-body tbody tr", has_text=title)
            expect(tr).to_be_visible()
            cells[title] = tr.locator("td").all_inner_texts()
        out["records"] = cells
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{world.base_url}/tasks")
        task = phone.locator(".task[data-id]", has_text="Undated chore").first
        expect(task).to_be_visible()
        out["phone due"] = task.locator(".t-due").text_content()
        browser.close()
    return out


async def test_rows_leave_out_no_date_and_empty_references(world: World) -> None:  # noqa: F811
    project_id = str(world.project)
    for i in range(3):
        await world.svc.add_item(title=f"Undated chore {i}", is_task=True, project_id=world.project)
    deal = RecordTypeDef(
        name="Deal",
        purpose="A deal with partner companies",
        fields=(
            FieldDef("title", FieldKind.TEXT, required=True),
            FieldDef("partners", FieldKind.REFERENCE, target_type="Company", many=True),
        ),
        summary_fields=("title", "partners"),
        key_fields=("title",),
    )
    await record_types.define_type(world.svc, world.project, deal, author="seed")
    for title, picked in (
        ("Solo deal", []),
        ("Shared deal", [world.ids["google"], world.ids["stripe"], await _company(world)]),
    ):
        await records.write_record(
            world.svc,
            world.project,
            "Deal",
            {"title": title, "partners": picked},
            upsert=False,
            author="seed",
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _rows(world, project_id))
    assert "No date" not in out["search"] and "No date" not in out["project"]
    assert out["phone due"] == ""
    empty, full = out["records"]["Solo deal"], out["records"]["Shared deal"]
    assert "0" not in [c.strip() for c in empty], empty
    assert any(c.strip() in ("Google, Stripe +1", "Stripe, Google +1") for c in full), full


async def _company(world: World) -> str:  # noqa: F811
    made = await records.write_record(
        world.svc, world.project, "Company", {"name": "Borealis"}, upsert=False, author="seed"
    )
    return str(made.record["id"])
