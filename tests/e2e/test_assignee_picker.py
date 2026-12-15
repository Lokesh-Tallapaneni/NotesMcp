# ruff: noqa: F811
"""The item's assignee is picked from its project's people; @ in the editor inserts a mention."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._item_props import show_property  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _page(pw: Any, seeded: Seeded, item_id: str) -> tuple[Any, Any]:
    browser = _launch(pw)
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    page.goto(f"{seeded.base_url}/item/{item_id}")
    return browser, page


def _assign(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, seeded, item_id)
        btn = show_property(page, "Assignee")
        expect(btn).to_have_text("Nobody")
        expect(page.locator("#assignee-opts [role=option]")).to_have_count(3)
        out["options"] = page.locator(
            "#assignee-opts [role=option] span:first-child"
        ).all_inner_texts()
        page.fill("#assignee-filter", "asha")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        expect(btn).to_have_text("Asha")
        out["toast"] = page.locator(".toast").last.inner_text()
        page.locator(".toast").last.get_by_role("button", name="Undo").click()
        expect(btn).to_have_text("Nobody")
        btn.click()
        page.fill("#assignee-filter", "Meera")
        expect(page.locator("#assignee-opts [role=option]").last).to_contain_text("Add Meera")
        page.keyboard.press("ArrowUp")
        page.keyboard.press("Enter")
        expect(btn).to_have_text("Meera")
        browser.close()
    return out


def _mention(seeded: Seeded, item_id: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, seeded, item_id)
        page.locator("#body-view.editable").focus()
        page.keyboard.press("Enter")
        area = page.locator("#body-text")
        area.fill("")
        area.type("ask @as")
        expect(page.locator('.menu[aria-label="Mention someone"] [role=option]')).to_have_count(1)
        page.keyboard.press("Enter")
        value = area.input_value()
        browser.close()
    return value


def _synced_text(seeded: Seeded, item_id: str) -> tuple[int, str]:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, seeded, item_id)
        dd = page.locator("#assignee-dd")
        expect(dd).to_be_visible()
        expect(page.locator("#assignee-btn")).to_have_count(0)
        out = (page.locator("#assignee-btn").count(), dd.inner_text())
        browser.close()
    return out


async def _local_task(seeded: Seeded, project_name: str) -> str:
    project = await seeded.svc.create_project(project_name)
    await seeded.svc.cache.add_local_person(str(project.id), "Asha")
    await seeded.svc.cache.add_local_person(str(project.id), "Mira")
    item = await seeded.svc.add_item(title="Fix tap", is_task=True, project_id=project.id)
    return str(item.id)


async def test_assignee_picker_sets_person_and_toasts(seeded: Seeded) -> None:
    item_id = await _local_task(seeded, "Picker home")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _assign(seeded, item_id))
    assert out["options"] == ["Nobody", "Asha", "Mira"]
    assert "Assigned to Asha: Fix tap" in out["toast"]
    row = await seeded.svc.cache.get_item_row(item_id)
    assert row is not None
    people = await seeded.svc.cache.list_project_people(str(row["project_id"]))
    assert "Meera" in [p.display_name for p in people]


async def test_at_inserts_mention_token_in_body(seeded: Seeded) -> None:
    item_id = await _local_task(seeded, "Mention home")
    value = await asyncio.to_thread(_in_browser_thread, lambda: _mention(seeded, item_id))
    assert value == "ask @[Asha](person:Asha) "


async def test_cannot_assign_shows_text_not_a_control(seeded: Seeded) -> None:
    await seeded.svc.cache.upsert_project(id="gh-p", source="github", external_id="o/r", name="o/r")
    await seeded.svc.cache.upsert_item(
        id="gh-1",
        source="github",
        external_id="o/r#1",
        external_url="https://github.com/o/r/issues/1",
        title="Synced",
        is_task=True,
        project_id="gh-p",
    )
    await seeded.svc.cache.set_assignee("gh-1", "octo")
    count, text = await asyncio.to_thread(_in_browser_thread, lambda: _synced_text(seeded, "gh-1"))
    assert count == 0
    assert text.startswith("octo")


def _assign_without_project(seeded: Seeded, item_id: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, seeded, item_id)
        btn = show_property(page, "Assignee")
        page.fill("#assignee-filter", "Meera")
        expect(page.locator("#assignee-opts [role=option]").last).to_contain_text("Add Meera")
        page.keyboard.press("ArrowUp")
        page.keyboard.press("Enter")
        expect(btn).to_have_text("Meera")
        text = btn.inner_text()
        browser.close()
    return text


async def test_a_task_without_a_project_takes_a_typed_name(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Inbox task", is_task=True)
    text = await asyncio.to_thread(
        _in_browser_thread, lambda: _assign_without_project(seeded, str(item.id))
    )
    assert text == "Meera"
