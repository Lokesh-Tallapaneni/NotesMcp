# ruff: noqa: E501, F811
"""E8 in a browser: Ctrl+K runs actions on the item in view; + Add task on a project; chart text; pinned phone tab (design E08)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import pick  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Each row's label (the text before its .meta line), read in one call from the DOM: the palette
# re-renders as its data arrives, and layout-based text drops line breaks mid-render.
_LABELS = "rows => rows.map(r => (r.querySelector('.meta')?.previousElementSibling?.textContent ?? '').trim())"


def palette_labels(page: Any) -> list[str]:
    """The labels of the palette's rows as they are at this moment."""
    labels: list[str] = page.eval_on_selector_all("#palette-list .pal-row", _LABELS)
    return labels


def _palette_flow(seeded: Seeded, item_id: str, project_name: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#title")).to_have_value("Palette target")
        page.keyboard.press("Control+k")
        expect(page.locator("#palette-list .pal-group", has_text="Actions")).to_be_visible()
        out["actions"] = palette_labels(page)[:12]
        # a typed fragment narrows the actions
        page.locator("#palette-input").fill("mov")
        expect(page.locator("#palette-list .pal-row", has_text="Move to project")).to_be_visible()
        # Move to project: second question inside the palette
        page.locator("#palette-list .pal-row", has_text="Move to project").first.click()
        expect(page.locator("#palette-input")).to_have_attribute(
            "placeholder", "Move to which project?"
        )
        page.locator("#palette-list .pal-row", has_text=project_name).first.wait_for()
        lists: list[str] = []
        page.on("request", lambda r: lists.append(r.url) if "/api/v1/projects?" in r.url else None)
        # Slower than the palette's pause, so each key asks for its choices.
        page.locator("#palette-input").press_sequentially(project_name[:4], delay=200)
        page.wait_for_timeout(300)
        row = page.locator("#palette-list .pal-row", has_text=project_name).first
        # The projects were read when the question opened; typing filters them here.
        out["project_reads"] = len(lists)
        row.click()
        expect(
            page.locator(".toast.show", has_text="Moved to " + project_name + ": Palette target")
        ).to_be_visible()
        expect(page.locator("#meta")).to_contain_text(project_name)
        # Add tag
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("tag")
        page.locator("#palette-list .pal-row", has_text="Add tag").first.click()
        page.locator("#palette-input").fill("urgent-ish")
        page.locator("#palette-list .pal-row", has_text="urgent-ish").first.click()
        expect(page.locator("#tags")).to_contain_text("#urgent-ish")
        # Complete, then the same palette offers Reopen
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("complete")
        page.locator("#palette-list .pal-row", has_text="Complete").first.click()
        expect(page.locator(".toast.show", has_text="Completed")).to_be_visible()
        expect(page.get_by_role("button", name="Reopen")).to_be_visible()
        page.keyboard.press("Control+k")
        expect(page.locator("#palette-list .pal-row", has_text="Reopen")).to_be_visible()
        out["after_done"] = palette_labels(page)[:3]
        # typing words that are not actions still offers the Search page
        page.locator("#palette-input").fill("zzz nothing")
        expect(page.locator("#palette-list .pal-row", has_text="See all results")).to_be_visible()
        out["see_all"] = (
            page.locator("#palette-list .pal-row", has_text="See all results")
            .first.inner_text()
            .split("\n")[0]
        )
        browser.close()
    return out


async def test_s01_palette_runs_actions_on_the_item_in_view(seeded: Seeded) -> None:
    project = await seeded.svc.create_project("Launch plan")
    item = await seeded.svc.add_item(title="Palette target", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _palette_flow(seeded, str(item.id), project.name)
    )
    assert out["actions"][:5] == [
        "Complete",
        "Snooze…",
        "Move to project…",
        "Put under another item…",
        "Waits on another item…",
    ]
    assert "Copy link" in out["actions"] and "Archive" in out["actions"]
    assert out["project_reads"] == 0, out
    assert out["after_done"][0] == "Reopen"
    assert out["see_all"].startswith("See all results for")


def _tasks_selection(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        rows = page.locator(".task[data-id]")
        pick(rows.nth(0))
        pick(rows.nth(1))
        page.keyboard.press("Control+k")
        row = page.locator("#palette-list .pal-row", has_text="2 selected").filter(
            has_text="Archive"
        )
        expect(row).to_be_visible()
        out["scope"] = row.first.inner_text()
        out["no_copy_link"] = page.locator("#palette-list .pal-row", has_text="Copy link").count()
        row.first.click()
        expect(page.locator(".toast.show", has_text="Archived 2 items")).to_be_visible()
        browser.close()
    return out


async def test_s02_palette_acts_on_the_selected_rows(seeded: Seeded) -> None:
    for t in ("Sel A", "Sel B", "Sel C"):
        await seeded.svc.add_item(title=t, is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks_selection(seeded))
    assert "2 selected" in out["scope"] and out["no_copy_link"] == 0


def _project_page(seeded: Seeded, project_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{seeded.base_url}/projects/{project_id}")
        # On a phone the + button is the one add, and it starts in this project.
        out["inline_add_shown"] = page.get_by_label("Add task to this project").is_visible()
        page.locator(".fab").click()
        dialog = page.locator("#new-item")
        expect(dialog.locator("select[name=project] option:checked")).to_have_text("Harbor launch")
        dialog.locator("input[name=title]").fill("Order samples fri #launch")
        dialog.get_by_role("button", name="Create", exact=True).click()
        expect(page.locator("#tasks", has_text="Order samples")).to_be_visible()
        out["tasks_n"] = page.locator("#tasks-n").inner_text()
        # the burn-up text is drawn at the type scale and the last date stays inside the chart
        page.get_by_role("tab", name="Overview").click()
        page.locator("#burn svg").wait_for()
        out["chart"] = page.evaluate(
            "(() => { const s = document.querySelector('#burn svg'); const r = s.getBoundingClientRect(); const vb = s.viewBox.baseVal;"
            " const t = [...s.querySelectorAll('text')]; const last = t[t.length - 1].getBoundingClientRect();"
            " return { scale: r.width / vb.width, lastRight: last.right, svgRight: r.right }; })()"
        )
        browser.close()
    return out


async def test_s03_add_task_on_a_project_and_a_readable_chart(seeded: Seeded) -> None:
    project = await seeded.svc.create_project("Harbor launch")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _project_page(seeded, str(project.id))
    )
    assert out["tasks_n"] == "1 open" and out["inline_add_shown"] is False
    assert 0.95 <= out["chart"]["scale"] <= 1.05
    assert out["chart"]["lastRight"] <= out["chart"]["svgRight"] + 1


def _due_undo(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#title")).to_have_value("Due undo target")
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("due")
        page.locator("#palette-list .pal-row", has_text="Set due date").first.click()
        page.locator("#palette-input").fill("tomorrow")
        page.locator("#palette-list .pal-row", has_text="Press Enter").first.click()
        expect(page.locator(".toast.show", has_text="Due date set")).to_be_visible()
        read = f"fetch('/api/v1/items/{item_id}').then(r => r.json()).then(j => j.item.due_at)"
        out["after_set"] = page.evaluate(read)
        page.locator(".toast.show").get_by_role("button", name="Undo").click()
        page.wait_for_timeout(800)
        out["after_undo"] = page.evaluate(read)
        browser.close()
    return out


async def test_s05_a_due_date_set_from_the_palette_can_be_undone(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Due undo target", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _due_undo(seeded, str(item.id)))
    assert out["after_set"] is not None and out["after_undo"] is None


def _assign_undo(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#title")).to_have_value("Assign undo target")
        requests: list[str] = []
        page.on("request", lambda r: requests.append(r.method + " " + r.url))
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("assign")
        page.locator("#palette-list .pal-row", has_text="Assign to").first.click()
        page.locator("#palette-input").fill("Robin")
        page.locator("#palette-list .pal-row", has_text="Add Robin").first.click()
        expect(
            page.locator(".toast.show", has_text="Assigned to Robin: Assign undo target")
        ).to_be_visible()
        read = f"fetch('/api/v1/items/{item_id}').then(r => r.json()).then(j => j.item.assignee)"
        out["after_set"] = page.evaluate(read)
        out["writes"] = [r for r in requests if not r.startswith("GET ")]
        page.locator(".toast.show").get_by_role("button", name="Undo").click()
        page.wait_for_timeout(800)
        out["after_undo"] = page.evaluate(read)
        browser.close()
    return out


async def test_an_assignee_set_from_the_palette_is_one_call_and_can_be_undone(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="Assign undo target", is_task=True)
    await seeded.svc.set_assignee(item.id, "Sam")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _assign_undo(seeded, str(item.id)))
    assert out["after_set"] == "Robin" and out["after_undo"] == "Sam", out
    assert [w.split("?")[0].rsplit("/api/v1", 1)[-1] for w in out["writes"]] == ["/items/bulk"], out


def _place_flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#title")).to_have_value("Placed task")
        out["project_field"] = page.locator("#meta").inner_text()
        page.get_by_role("button", name="Add what it waits on").click()
        expect(page.locator("#palette-input")).to_have_attribute(
            "placeholder", "Waits on which item? Type to search"
        )
        page.locator("#palette-input").fill("Ship it")
        page.locator("#palette-list .pal-row", has_text="Ship it").first.click()
        expect(page.locator(".toast.show", has_text="now waits on Ship it")).to_be_visible()
        expect(page.locator("#waits")).to_contain_text("Ship it")
        page.get_by_role("button", name="Put under another item").click()
        page.locator("#palette-input").fill("Launch epic")
        page.locator("#palette-list .pal-row", has_text="Launch epic").first.click()
        expect(page.locator("#crumbs")).to_contain_text("Launch epic")
        out["parent_button"] = page.locator("#place-parent").inner_text()
        browser.close()
    return out


async def test_an_item_page_sets_its_project_parent_and_what_it_waits_on(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Placed task", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _place_flow(seeded, str(item.id)))
    assert "Project" not in out["project_field"] and "Source" not in out["project_field"]
    assert out["parent_button"] == "Change parent"


def _parent_flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    errors: list[str] = []
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"{seeded.base_url}/item/{item_id}")
        expect(page.locator("#title")).to_have_value("Loose task")
        page.get_by_role("button", name="Put under another item").click()
        page.locator("#palette-input").fill("Launch epic")
        page.locator("#palette-list .pal-row", has_text="Launch epic").first.click()
        toast = page.locator(".toast.show", has_text="Put under Launch epic: Loose task")
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator(".toast.show", has_text="parent_id")).to_have_count(0)
        page.wait_for_timeout(300)
        out["after_undo"] = page.evaluate(
            f"NM.server.items.get('{item_id}').then(function (d) {{ return d.item.parent_id; }})"
        )
        page.get_by_role("button", name="Put under another item").click()
        page.locator("#palette-input").fill("Launch epic")
        page.locator("#palette-list .pal-row", has_text="Launch epic").first.click()
        expect(page.locator("#crumbs")).to_contain_text("Launch epic")
        page.get_by_role("button", name="Change parent").click()
        page.locator("#palette-list .pal-row", has_text="No parent").first.click()
        expect(
            page.locator(".toast.show", has_text="No longer under another item: Loose task")
        ).to_be_visible()
        out["after_clear"] = page.evaluate(
            f"NM.server.items.get('{item_id}').then(function (d) {{ return d.item.parent_id; }})"
        )
        browser.close()
    out["errors"] = errors
    return out


async def test_no_parent_and_undo_of_a_first_parent_take_the_item_out(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Loose task", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _parent_flow(seeded, str(item.id)))
    assert out == {"after_undo": None, "after_clear": None, "errors": []}


def _tick_flow(seeded: Seeded, item_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    read = f"NM.server.items.get('{item_id}').then(function (d) {{ return d.item.body; }})"
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        box = page.locator(".body input[type=checkbox]").first
        box.click()
        expect(box).to_be_checked()
        out["item_ticked"] = page.evaluate(read)
        page.goto(f"{seeded.base_url}/notes?note={item_id}")
        box = page.locator("#note-pane .body input[type=checkbox]").first
        expect(box).to_be_checked()
        box.click()
        expect(box).not_to_be_checked()
        expect(box).to_be_enabled()
        out["notes_unticked"] = page.evaluate(read)
        browser.close()
    return out


async def test_a_body_checkbox_ticks_its_line_on_the_item_page_and_in_notes(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Packing list", body="- [ ] one\n- [ ] two\n")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tick_flow(seeded, str(item.id)))
    assert out == {
        "item_ticked": "- [x] one\n- [ ] two\n",
        "notes_unticked": "- [ ] one\n- [ ] two\n",
    }


def _empty_and_typed(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.keyboard.press("Control+k")
        expect(page.locator("#palette-list .pal-row").first).to_be_visible()
        groups = "els => els.map(e => e.textContent.trim())"
        out["empty_groups"] = page.eval_on_selector_all("#palette-list .pal-group", groups)
        out["hint_shown"] = page.locator("#palette-hint").is_visible()
        page.locator("#palette-input").fill("tas")
        expect(page.locator("#palette-list .pal-row", has_text="See all results")).to_be_visible()
        out["typed_groups"] = page.eval_on_selector_all("#palette-list .pal-group", groups)
        out["last"] = palette_labels(page)[-1]
        out["hint_while_typing"] = page.locator("#palette-hint").is_visible()
        browser.close()
    return out


async def test_an_empty_palette_shows_commands_and_see_all_comes_last(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _empty_and_typed(seeded))
    assert "Go to" not in out["empty_groups"] and "Commands" in out["empty_groups"], out
    assert out["hint_shown"] is True and out["hint_while_typing"] is False, out
    # Pages come up as you type, and the way to every result stays the last row.
    assert "Go to" in out["typed_groups"], out
    assert out["typed_groups"][-1] == "More" and out["last"].startswith("See all results"), out
