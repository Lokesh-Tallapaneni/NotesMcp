# ruff: noqa: F811
"""C33: per-field tick boxes, plain kind names, option chips, templates or CSV for a new type."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_records_ui import World, _browse, world  # noqa: E402, F401

pytestmark = pytest.mark.e2e

CSV = (
    "Full name,Email,Stage,Amount,Signed on\n"
    '"Lee, Ann",ann@example.com,won,1200,2026-11-02\n'
    "Bo,bo@example.com,won,300,2026-11-05\n"
    "Cy,cy@example.com,lost,80,2026-11-09\n"
    "Di,di@example.com,won,95,2026-11-12\n"
)


def _ticks(page: Any, name: str) -> list[str]:
    rows = page.locator("[data-field-row]").all()
    return [
        r.locator('[name="name"]').input_value()
        for r in rows
        if r.locator(f'[name="{name}"]').is_checked()
    ]


def _editor(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        new = f"{world.base_url}/records/{world.project}/_new/schema"
        page.goto(new)
        expect(page.locator("#schema-start")).to_be_visible()
        page.get_by_role("button", name="Deals").click()
        expect(page.locator("[data-field-row]")).to_have_count(5)
        out["start_hidden"] = page.locator("#schema-start").is_hidden()
        out["name"] = page.locator("#schema-name").input_value()
        out["kinds"] = [
            r.locator('[name="kind"] option:checked').inner_text()
            for r in page.locator("[data-field-row]").all()
        ]
        out["lists"], out["key"] = _ticks(page, "summary"), _ticks(page, "key")
        stage = page.locator("[data-field-row]").nth(1)
        stage.get_by_role("button", name="Remove option Lost from Stage").click()
        stage.locator('[name="option_new"]').fill("Closed, lost")
        stage.locator('[name="option_new"]').press("Enter")
        # Identifies a record ticks Required: a key field must be filled in.
        owner = page.locator("[data-field-row]").nth(4)
        owner.locator('[name="key"]').check()
        out["owner_required"] = owner.locator('[name="required"]').is_checked()
        owner.locator('[name="kind"]').select_option("list")
        out["list_ticks"] = [
            owner.locator('[name="summary"]').is_disabled(),
            owner.locator('[name="key"]').is_checked(),
        ]
        owner.locator('[name="kind"]').select_option("text")
        page.locator("#schema-save").click()
        page.wait_for_url(f"{world.base_url}/records/{world.project}/Deal")
        page.goto(f"{world.base_url}/records/{world.project}/Deal/schema")
        expect(page.locator("[data-field-row]")).to_have_count(5)
        out["saved_options"] = (
            page.locator("[data-field-row]")
            .nth(1)
            .locator("[data-opt]")
            .evaluate_all("els => els.map(e => e.dataset.opt)")
        )
        out["saved_lists"], out["saved_key"] = _ticks(page, "summary"), _ticks(page, "key")
        out["no_start_on_edit"] = page.locator("#schema-start").count()
        # A CSV file's header row and sample values become the fields of a new type.
        page.goto(new)
        page.locator("#schema-csv").set_input_files(
            files=[{"name": "leads.csv", "mimeType": "text/csv", "buffer": CSV.encode()}]
        )
        expect(page.locator("[data-field-row]")).to_have_count(5)
        out["csv_name"] = page.locator("#schema-name").input_value()
        out["csv_fields"] = [
            [
                r.locator('[name="name"]').input_value(),
                r.locator('[name="kind"]').input_value(),
            ]
            for r in page.locator("[data-field-row]").all()
        ]
        out["csv_note"] = page.locator("#schema-note").inner_text()
        return out

    return _browse(world, go)


async def test_the_schema_editor_ticks_names_and_starts_from_templates(world: World) -> None:
    out = await asyncio.to_thread(_editor, world)
    assert out["start_hidden"] is True and out["name"] == "Deal", out
    assert out["kinds"] == ["Text", "One of a list", "Money", "Date", "Text"], out
    assert out["lists"] == ["title", "stage", "amount"] and out["key"] == ["title"], out
    assert out["owner_required"] is True, out
    assert out["list_ticks"] == [True, False], out
    assert out["saved_options"] == ["Lead", "Qualified", "Proposal", "Won", "Closed, lost"], out
    assert out["saved_lists"] == ["title", "stage", "amount"], out
    assert out["saved_key"] == ["title"], out
    assert out["no_start_on_edit"] == 0, out
    assert out["csv_name"] == "Leads", out
    assert out["csv_fields"] == [
        ["full_name", "text"],
        ["email", "email"],
        ["stage", "enum"],
        ["amount", "number"],
        ["signed_on", "date"],
    ], out
    assert "5 columns read from leads.csv" in out["csv_note"], out
