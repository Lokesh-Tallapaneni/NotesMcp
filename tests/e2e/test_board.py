# ruff: noqa: F811
"""Boards: records in one column per option of an enum field, and tasks in To do, Doing and Done.

A card moves by drag or by Shift+arrow, the write names the move in a toast with Undo, and a record
changed elsewhere since the board read it is not overwritten: the card goes back."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from playwright.sync_api import expect  # noqa: E402

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef  # noqa: E402
from notesmcp.services import record_types, records  # noqa: E402
from tests.e2e._tasks_menus import open_display  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

HDR = {"X-Requested-With": "NotesMCP"}
DEAL = RecordTypeDef(
    name="Deal",
    purpose="deals",
    fields=(
        FieldDef("name", FieldKind.TEXT, required=True),
        FieldDef("stage", FieldKind.ENUM, options=("new", "won")),
        FieldDef("amount", FieldKind.NUMBER),
    ),
)


def _column_titles(page: Any, key: str) -> list[str]:
    return page.locator(f'[data-col="{key}"] .board-card .title').all_inner_texts()


def _record_board(seeded: Seeded, project: str, ids: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        # No live stream: the board must not hear of the other tab's change, so its move is stale.
        page.route("**/api/v1/events**", lambda route: route.abort())
        page.goto(f"{base}/records/{project}/Deal")
        page.wait_for_selector(".rec-table, .empty")
        page.locator("#rec-display").click()
        page.locator('#display-menu [data-layout="board"]').click()
        page.wait_for_selector(".board-card")
        # A board has no columns to pick: Display offers only the layout there.
        out["columns_hidden"] = (
            "Columns" not in page.locator("#display-menu .menu-head").all_inner_texts()
        )
        page.keyboard.press("Escape")
        out["url_board"] = "layout=board" in page.url
        out["heads"] = page.locator(".board-head span:first-child").all_inner_texts()
        out["counts"] = page.locator(".board-head .nums").all_inner_texts()
        out["new"] = _column_titles(page, "new")
        out["none"] = _column_titles(page, "")
        # Keys: Shift+Right moves the focused card one column on and keeps it focused.
        page.locator(f'[data-card="{ids["Acme"]}"]').focus()
        page.keyboard.press("Shift+ArrowRight")
        expect(page.locator(".toast").last).to_contain_text("Moved to won: Acme")
        out["won_after_key"] = _column_titles(page, "won")
        out["focus_kept"] = page.evaluate("document.activeElement.dataset.card") == ids["Acme"]
        stored = page.request.post(
            f"{base}/api/v1/records/find",
            data={"project_id": project, "type_name": "Deal", "record_id": ids["Acme"]},
            headers=HDR,
        ).json()
        out["stored_stage"] = stored["items"][0]["stage"]
        page.locator(".toast").last.get_by_role("button", name="Undo").click()
        expect(page.locator('[data-col="new"] .board-card .title', has_text="Acme")).to_be_visible()
        # Drag: a card dropped on "No value" clears the field.
        page.drag_and_drop(f'[data-card="{ids["Beta"]}"]', '[data-col=""]')
        expect(page.locator(".toast").last).to_contain_text("Moved to No value: Beta")
        out["none_after_drag"] = _column_titles(page, "")
        # Changed in another tab since the board read it: refused, and the card goes back.
        page.request.post(
            f"{base}/api/v1/records",
            data={
                "project_id": project,
                "type_name": "Deal",
                "record_id": ids["Cobalt"],
                "values": {"amount": 9},
            },
            headers=HDR,
        )
        page.locator(f'[data-card="{ids["Cobalt"]}"]').focus()
        page.keyboard.press("Shift+ArrowRight")
        expect(page.locator(".toast").last).to_contain_text("Changed somewhere else")
        expect(
            page.locator('[data-col="new"] .board-card .title', has_text="Cobalt")
        ).to_be_visible()
        stale = page.request.post(
            f"{base}/api/v1/records/find",
            data={"project_id": project, "type_name": "Deal", "record_id": ids["Cobalt"]},
            headers=HDR,
        ).json()
        out["stale_stage"] = stale["items"][0]["stage"]
        # The layout is part of the link: a reload shows the board again.
        page.reload()
        page.wait_for_selector(".board-card")
        out["reload_board"] = page.locator(".board").count() == 1
        browser.close()
        out["errors"] = errors
    return out


async def test_records_move_between_the_columns_of_an_enum_field(seeded: Seeded) -> None:
    svc = seeded.svc
    project = str((await svc.create_project("Sales")).id)
    await record_types.define_type(svc, project, DEAL, author="seed")
    ids = {}
    for name, stage in (("Acme", "new"), ("Beta", "won"), ("Cobalt", "new"), ("Delta", None)):
        values: dict[str, Any] = {"name": name}
        if stage:
            values["stage"] = stage
        made = await records.write_record(svc, project, "Deal", values, author="seed")
        ids[name] = made.record["id"]
    out = await asyncio.to_thread(_in_browser_thread, lambda: _record_board(seeded, project, ids))
    assert out["url_board"] is True
    assert out["heads"] == ["new", "won", "No value"]
    assert out["counts"] == ["2", "1", "1"]
    assert sorted(out["new"]) == ["Acme", "Cobalt"] and out["none"] == ["Delta"]
    assert out["columns_hidden"] is True
    assert out["won_after_key"][0] == "Acme" and out["focus_kept"] is True
    assert out["stored_stage"] == "won"
    assert sorted(out["none_after_drag"]) == ["Beta", "Delta"]
    assert out["stale_stage"] == "new"
    assert out["reload_board"] is True
    assert out["errors"] == []


def _task_board(seeded: Seeded, ids: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["layout_hidden"] = open_display(page).locator("#layout").is_hidden()
        page.locator('#group [data-g="status"]').click()
        expect(page.locator("#layout")).to_be_visible()
        page.locator('#layout [data-layout="board"]').click()
        page.wait_for_selector(".board-card")
        out["heads"] = page.locator(".board-head span:first-child").all_inner_texts()
        out["list_hidden"] = page.locator("#task-cols").is_hidden()
        out["doing"] = _column_titles(page, "doing")
        card = page.locator(f'[data-card="{ids["plan"]}"]')
        card.focus()
        page.keyboard.press("Shift+ArrowRight")
        expect(page.locator(".toast").last).to_contain_text("Doing: plan the launch")
        item = page.request.get(f"{base}/api/v1/items/{ids['plan']}").json()["item"]
        out["tagged"] = "doing" in [t.lower() for t in item.get("tag_names") or []]
        page.keyboard.press("Shift+ArrowRight")
        expect(page.locator(".toast").last).to_contain_text("Completed: plan the launch")
        out["done"] = page.request.get(f"{base}/api/v1/items/{ids['plan']}").json()["item"]["done"]
        page.locator(".toast").last.get_by_role("button", name="Undo").click()
        page.wait_for_timeout(500)
        again = page.request.get(f"{base}/api/v1/items/{ids['plan']}").json()["item"]
        out["reopened"] = not again["done"]
        browser.close()
        out["errors"] = errors
    return out


async def test_tasks_move_between_to_do_doing_and_done(seeded: Seeded) -> None:
    plan = await seeded.svc.add_item(title="plan the launch", is_task=True)
    await seeded.svc.add_item(title="already going", is_task=True, tags=["doing"])
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _task_board(seeded, {"plan": str(plan.id)})
    )
    assert out["layout_hidden"] is True
    assert out["heads"] == ["To do", "Doing", "Done"]
    assert out["list_hidden"] is True
    assert out["doing"] == ["already going"]
    assert out["tagged"] is True
    assert out["done"] is True
    assert out["reopened"] is True
    assert out["errors"] == []


def _stale_form(seeded: Seeded, project: str, record_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/record/{record_id}")
        page.locator("#rec-edit").click()
        page.locator("#record-dialog").wait_for()
        page.request.post(
            f"{base}/api/v1/records",
            data={
                "project_id": project,
                "type_name": "Deal",
                "record_id": record_id,
                "values": {"amount": 5},
            },
            headers=HDR,
        )
        page.locator("#f-amount").fill("7")
        page.locator("#record-save").click()
        expect(page.locator("#record-form-error")).to_contain_text("changed somewhere else")
        out["still_open"] = page.locator("#record-dialog").is_visible()
        stored = page.request.post(
            f"{base}/api/v1/records/find",
            data={"project_id": project, "type_name": "Deal", "record_id": record_id},
            headers=HDR,
        ).json()
        out["amount"] = stored["items"][0]["amount"]
        browser.close()
    return out


async def test_the_record_form_does_not_overwrite_a_change_made_since_it_opened(
    seeded: Seeded,
) -> None:
    svc = seeded.svc
    project = str((await svc.create_project("Sales")).id)
    await record_types.define_type(svc, project, DEAL, author="seed")
    made = await records.write_record(svc, project, "Deal", {"name": "Acme"}, author="seed")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _stale_form(seeded, project, made.record["id"])
    )
    assert out == {"still_open": True, "amount": 5}


STRICT_DEAL = RecordTypeDef(
    name="Pipeline",
    purpose="deals",
    fields=(
        FieldDef("name", FieldKind.TEXT, required=True),
        FieldDef("stage", FieldKind.ENUM, options=("new", "won"), required=True),
    ),
    mode="report",
)


def _every_record_on_the_board(seeded: Seeded, project: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/records/{project}/Pipeline")
        page.wait_for_selector(".rec-table")
        out["table_sub"] = page.locator("#sub").inner_text()
        page.locator("#rec-display").click()
        page.locator('#display-menu [data-layout="board"]').click()
        page.keyboard.press("Escape")
        page.wait_for_selector(".board-card")
        out["heads"] = page.locator(".board-head span:first-child").all_inner_texts()
        out["counts"] = page.locator(".board-head .nums").all_inner_texts()
        out["none"] = _column_titles(page, "")
        out["other"] = page.locator(".board-col:last-child .board-card").all_inner_texts()
        out["board_sub"] = page.locator("#sub").inner_text()
        card = page.locator('.board-card:has-text("Acme")')
        card.focus()
        page.keyboard.press("Shift+ArrowRight")
        page.keyboard.press("Shift+ArrowRight")
        page.wait_for_timeout(400)
        out["won_after"] = _column_titles(page, "won")
        out["none_after"] = _column_titles(page, "")
        browser.close()
    return out


async def test_the_board_shows_every_record_even_with_no_or_an_unknown_value(
    seeded: Seeded,
) -> None:
    svc = seeded.svc
    project = str((await svc.create_project("Pipe")).id)
    await record_types.define_type(svc, project, STRICT_DEAL, author="seed")
    for name, stage in (("Acme", "new"), ("Beta", "won"), ("Cobalt", None), ("Dune", "lost")):
        values: dict[str, Any] = {"name": name}
        if stage:
            values["stage"] = stage
        await records.write_record(svc, project, "Pipeline", values, author="seed")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _every_record_on_the_board(seeded, project)
    )
    assert out["heads"] == ["new", "won", "No value", "Other values"]
    assert out["counts"] == ["1", "1", "1", "1"]
    assert out["none"] == ["Cobalt"]
    assert "Dune" in out["other"][0] and "lost" in out["other"][0]
    assert out["board_sub"].split(" · ")[0] == out["table_sub"].split(" · ")[0] == "4 records"
    # A required field: Shift+Right stops at won, never into No value.
    assert "Acme" in out["won_after"] and "Acme" not in out["none_after"]


def _move_with_live(seeded: Seeded, project: str, card: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/records/{project}/Deal")
        page.wait_for_selector(".rec-table, .empty")
        page.locator("#rec-display").click()
        page.locator('#display-menu [data-layout="board"]').click()
        page.wait_for_selector(".board-card")
        page.keyboard.press("Escape")
        page.locator(f'[data-card="{card}"]').focus()
        page.keyboard.press("Shift+ArrowRight")
        expect(page.locator(".toast").last).to_contain_text("Moved to won")
        # Long enough for the server's announcement of this move to arrive.
        page.wait_for_timeout(1000)
        focused = page.evaluate("document.activeElement.dataset.card")
        browser.close()
        return {"focused": focused == card}


async def test_a_board_move_keeps_focus_when_its_own_change_comes_back_live(
    seeded: Seeded,
) -> None:
    project = str((await seeded.svc.create_project("Sales")).id)
    await record_types.define_type(seeded.svc, project, DEAL, author="seed")
    made = await records.write_record(
        seeded.svc, project, "Deal", {"name": "Acme", "stage": "new"}, author="seed"
    )
    card = made.record["id"]
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _move_with_live(seeded, project, card)
    )
    assert out == {"focused": True}
