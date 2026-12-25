# ruff: noqa: F811
"""Tasks keeps its place: the address, the cursor, the peek and the order of its groups."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import open_display  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _page(pw: Any, url: str) -> Any:
    page = _launch(pw).new_context(viewport={"width": 1280, "height": 900}).new_page()
    page.goto(url)
    page.locator(".task[data-id]").first.wait_for()
    return page


HEADS = ".group-head > span:first-child"
FOCUSED = "document.activeElement.getAttribute('data-id')"


def _address(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/tasks")
        page.locator("[data-tab=nodue]").click()
        open_display(page).locator("[data-g=status]").click()
        page.keyboard.press("Escape")
        with page.expect_response(lambda r: "q=keep" in r.url):
            page.fill("#filter", "keep")
        expect(page.locator(".task[data-id]")).to_have_count(2)
        page.reload()
        expect(page.locator(".task[data-id]")).to_have_count(2)
        return {
            "tab": page.locator("[data-tab=nodue]").get_attribute("aria-selected"),
            "group": page.locator("#group [aria-pressed=true]").get_attribute("data-g"),
            "search": page.input_value("#filter"),
        }


async def test_a_reload_keeps_the_tab_grouping_and_search(seeded: Seeded) -> None:
    for n in range(2):
        await seeded.svc.add_item(title=f"Keep {n}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _address(seeded))
    assert out == {"tab": "true", "group": "status", "search": "keep"}


def _peek(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/tasks")
        width = "document.querySelector('.task').getBoundingClientRect().width"
        before = page.evaluate(width)
        page.keyboard.press("j")
        out = {"closed_at_first": page.locator("#peek").is_hidden()}
        here = page.evaluate(FOCUSED)
        assert here, "j puts the focus on a row"
        page.keyboard.press("Space")
        expect(page.locator("#peek")).to_be_visible()
        out["same_width"] = page.evaluate(width) == before
        out["row_keeps_focus_open"] = page.evaluate(FOCUSED) == here
        page.keyboard.press("Escape")
        out["escape_closes"] = page.locator("#peek").is_hidden()
        out["row_keeps_focus"] = page.evaluate(FOCUSED) == here
        return out


async def test_the_peek_opens_over_the_list_and_escape_closes_it(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Peek here", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _peek(seeded))
    assert all(out.values()), out


def _next_row(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/tasks?group=none")
        ids = page.eval_on_selector_all(".task[data-id]", "rs => rs.map(r => r.dataset.id)")
        page.keyboard.press("j")
        page.keyboard.press("x")
        expect(page.locator(f'.task[data-id="{ids[0]}"]')).to_have_count(0)
        out = {"after_x": page.evaluate(FOCUSED) == ids[1]}
        page.locator(f'.task[data-id="{ids[1]}"] [data-menu]').click()
        page.get_by_role("menuitem", name="Tomorrow").click()
        expect(page.locator(f'.task[data-id="{ids[1]}"] .t-due')).to_have_text("Tomorrow")
        out["toast"] = page.locator(".toast.show", has_text="Due tomorrow").count() == 1
        return out


async def test_x_moves_on_to_the_next_row_and_the_menu_sets_a_day(seeded: Seeded) -> None:
    for n in range(3):
        await seeded.svc.add_item(title=f"Row {n}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _next_row(seeded))
    assert out == {"after_x": True, "toast": True}


def _groups(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/tasks?q=Grouped")
        out = {"project": page.locator(HEADS).all_inner_texts()}
        late = page.locator(".task", has_text="Grouped late")
        out["said"] = late.inner_text().count("overdue")
        page.goto(f"{seeded.base_url}/tasks?q=Grouped&group=due")
        page.locator(".task[data-id]").first.wait_for()
        out["due"] = page.locator(HEADS).all_inner_texts()
        return out


async def test_groups_are_named_by_path_and_overdue_comes_first(seeded: Seeded) -> None:
    top = await seeded.svc.create_project("Zoo")
    sub = await seeded.svc.create_project("Birds", parent_id=top.id)
    late = datetime.now(UTC) - timedelta(days=3)
    await seeded.svc.add_item(title="Grouped loose", is_task=True)
    await seeded.svc.add_item(title="Grouped late", is_task=True, project_id=sub.id, due_at=late)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _groups(seeded))
    assert out["project"] == ["Zoo › Birds", "No project"]  # noqa: RUF001
    assert out["due"] == ["Overdue", "No due date"]
    assert out["said"] == 1
