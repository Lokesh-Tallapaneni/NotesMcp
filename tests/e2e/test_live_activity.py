# ruff: noqa: F811
"""Activity, Archive and Item history against real recorded changes (nothing stubbed)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from notesmcp.security import api_keys as ak  # noqa: E402
from notesmcp.security.scope import Actor, acting_as  # noqa: E402
from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e

AGENT = Actor(prefix="nmk_laptop", label="claude-laptop", scope="write")
H = {"X-Requested-With": "NotesMCP"}


async def _make_history(seeded: Seeded) -> dict[str, str]:
    """An agent edit, an agent archive, a refused write from a read-only key and a human edit."""
    svc = seeded.svc
    edited = await svc.add_item(title="Edited by an agent", is_task=True)
    archived = await svc.add_item(title="Archived by an agent", is_task=True)
    human = await svc.add_item(title="Finished by you", is_task=True)
    with acting_as(AGENT):
        await svc.update_item(edited.id, title="Edited by an agent (v2)")
        await svc.archive_item(archived.id)
    with acting_as(Actor(prefix="local", label="local", scope="admin", kind="person")):
        await svc.update_item(edited.id, body="Reworded by you")
    await svc.mark_done(human.id)
    minted = await ak.mint(svc.cache, label="ci-agent", scope="read")
    return {
        "edited": str(edited.id),
        "archived": str(archived.id),
        "human": str(human.id),
        "read_token": minted.token,
    }


def _activity(seeded: Seeded, ids: dict[str, str]) -> dict[str, object]:
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        refused = page.request.patch(
            f"{base}/api/v1/items/{ids['human']}",
            data={"archived": True},
            headers={**H, "Authorization": f"Bearer {ids['read_token']}"},
        )
        out["refused_status"] = refused.status
        page.goto(f"{base}/activity")
        page.locator("#list .row", has_text="Edited by an agent").first.wait_for()
        out["rows"] = page.locator("#list .row").count()
        page.get_by_label("Kind of change").select_option("refused")
        page.wait_for_timeout(150)
        refused_rows = page.locator("#list .row").all_inner_texts()
        out["refused_rows"] = refused_rows
        out["refused_has_revert"] = page.locator("#list [data-act-revert]").count()
        page.get_by_label("Kind of change").select_option("review")
        page.wait_for_timeout(150)
        out["review_rows"] = page.locator("#list .row").all_inner_texts()
        page.get_by_label("Kind of change").select_option("all")
        page.get_by_label("Action").select_option("mark_done")
        page.wait_for_timeout(150)
        out["done_rows"] = page.locator("#list .row").all_inner_texts()
        with page.expect_download() as download:
            page.get_by_role("button", name="Export CSV").click()
        out["csv"] = Path(str(download.value.path())).read_text(encoding="utf-8").splitlines()
        browser.close()
    return out


async def test_activity_filters_and_exports_real_changes(seeded: Seeded) -> None:
    ids = await _make_history(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _activity(seeded, ids))
    assert out["refused_status"] == 403
    refused = " ".join(out["refused_rows"])  # type: ignore[arg-type]
    assert "ci-agent" in refused and out["refused_has_revert"] == 0
    review = " ".join(out["review_rows"])  # type: ignore[arg-type]
    assert "claude-laptop" in review and "ci-agent" not in review
    done = " ".join(out["done_rows"])  # type: ignore[arg-type]
    assert "Finished by you" in done and "claude-laptop" not in done
    csv_lines = out["csv"]
    assert csv_lines[0] == "time,actor,action,item,review"  # type: ignore[index]
    assert len(csv_lines) == 2 and "Finished by you" in csv_lines[1]  # type: ignore[arg-type,index]


def _archive_and_history(seeded: Seeded, ids: dict[str, str]) -> dict[str, object]:
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/archive")
        row = page.locator("tbody tr", has_text="Archived by an agent")
        row.wait_for()
        out["archived_by"] = row.locator("td").nth(2).inner_text().strip()
        page.goto(f"{base}/item/{ids['edited']}")
        page.locator("#hist .hist").first.wait_for()
        out["all"] = page.locator("#hist .hist").count()
        page.get_by_role("tab", name="Syncs").click()
        out["syncs"] = page.locator("#hist .hist").all_inner_texts()
        page.get_by_role("tab", name="People").click()
        out["people"] = page.locator("#hist .hist").all_inner_texts()
        page.get_by_role("tab", name="Agents").click()
        out["agents"] = page.locator("#hist .hist").all_inner_texts()
        browser.close()
    return out


async def test_archive_and_item_history_attribute_real_agent_changes(seeded: Seeded) -> None:
    ids = await _make_history(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive_and_history(seeded, ids))
    assert str(out["archived_by"]).endswith("claude-laptop")
    assert out["all"] == 3
    # The unkeyed create is the owner's own action ("You"); only housekeeping is filed under Syncs.
    assert out["syncs"] == []
    assert len(out["people"]) == 2 and all("You" in p for p in out["people"])  # type: ignore[arg-type,union-attr]
    assert len(out["agents"]) == 1 and "claude-laptop" in out["agents"][0]  # type: ignore[arg-type,index]


def _inbox_keys(seeded: Seeded, titles: dict[str, str]) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        page.locator("#list .row", has_text="claude-laptop").first.wait_for()
        out["hint"] = page.locator("#inbox-keys").inner_text()
        before = page.locator("#list .row").count()
        page.keyboard.press("a")
        page.wait_for_timeout(300)
        out["a_without_focus"] = page.locator("#list .row").count() == before
        page.keyboard.press("j")
        first = page.locator("#list .row").first.inner_text()
        out["focused"] = "Second edit" in first or "First edit" in first
        page.keyboard.press("a")
        page.locator(".toast.show", has_text="Kept").wait_for()
        page.wait_for_timeout(300)
        page.keyboard.press("j")
        page.keyboard.press("r")
        page.locator(".toast.show", has_text="Undone").wait_for()
        browser.close()
    return out


async def test_inbox_keys_keep_and_revert_real_agent_changes(seeded: Seeded) -> None:
    svc = seeded.svc
    first = await svc.add_item(title="Original one", is_task=True)
    second = await svc.add_item(title="Original two", is_task=True)
    with acting_as(AGENT):
        await svc.update_item(first.id, title="First edit")
        await svc.update_item(second.id, title="Second edit")
    pending = await svc.cache.count_unreviewed_changes()
    assert pending >= 2
    out = await asyncio.to_thread(_in_browser_thread, lambda: _inbox_keys(seeded, {}))
    assert "move" in str(out["hint"]) and out["a_without_focus"] is True and out["focused"] is True
    assert await svc.cache.count_unreviewed_changes() == pending - 2
    titles = {str(i.id): i.title for i in await svc.find_items()}
    kept = [t for t in titles.values() if t in {"First edit", "Second edit"}]
    reverted = [t for t in titles.values() if t in {"Original one", "Original two"}]
    assert len(kept) == 1 and len(reverted) == 1


def _mobile_inbox(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{seeded.base_url}/review")
        phone.locator("#list .row", has_text="claude-laptop").first.wait_for()
        out["hints_hidden"] = phone.locator("#inbox-keys").is_hidden()
        row = phone.locator("#list .row", has_text="claude-laptop").first
        row_box = row.bounding_box()
        accept = row.get_by_role("button", name="Keep").bounding_box()
        revert = row.get_by_role("button", name="Undo").bounding_box()
        assert row_box and accept and revert
        out["buttons_below_text"] = accept["y"] > row_box["y"] + 40
        out["revert_left_of_accept"] = revert["x"] < accept["x"]
        out["buttons_wide"] = accept["width"] > 120 and revert["width"] > 120
        out["no_overflow"] = bool(
            phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
        )
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        desktop.goto(f"{seeded.base_url}/review")
        desktop.locator("#list .row", has_text="claude-laptop").first.wait_for()
        out["desktop_hints"] = desktop.locator("#inbox-keys").is_visible()
        browser.close()
    return out


async def test_mobile_inbox_stacks_accept_and_revert_under_the_change(seeded: Seeded) -> None:
    svc = seeded.svc
    item = await svc.add_item(title="Original", is_task=True)
    with acting_as(AGENT):
        await svc.update_item(item.id, title="Edited on a phone test")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _mobile_inbox(seeded))
    assert out == {
        "hints_hidden": True,
        "buttons_below_text": True,
        "revert_left_of_accept": True,
        "buttons_wide": True,
        "no_overflow": True,
        "desktop_hints": True,
    }


def _mobile_item(seeded: Seeded, item_id: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{seeded.base_url}/item/{item_id}")
        phone.locator("#actions .btn").first.wait_for()
        bar = phone.locator("#actions").bounding_box()
        tabbar = phone.locator(".tabbar").bounding_box()
        assert bar and tabbar
        out["bar_above_tabbar"] = abs((bar["y"] + bar["height"]) - tabbar["y"]) < 2
        out["bar_full_width"] = bar["width"] >= 388
        out["fab_hidden"] = phone.locator(".fab").is_hidden()
        out["no_overflow"] = bool(
            phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
        )
        buttons = phone.locator("#actions .btn").all_inner_texts()
        out["actions"] = [b.strip() for b in buttons]
        browser.close()
    return out


async def test_mobile_item_has_a_bottom_action_bar_and_nothing_overlaps(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Phone item", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _mobile_item(seeded, str(item.id)))
    assert out["bar_above_tabbar"] and out["bar_full_width"]
    assert out["fab_hidden"] and out["no_overflow"]
    assert "Complete" in out["actions"] and "Archive" in out["actions"]  # type: ignore[operator]


def _mobile_map(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{seeded.base_url}/map")
        phone.locator("#view table.grid").wait_for()
        out["list_default"] = phone.locator("svg[aria-label='Dependency map']").count() == 0
        out["note"] = phone.get_by_text("The graph view needs a wider screen").count() == 1
        out["graph_button_hidden"] = phone.locator("[data-view=graph]").is_hidden()
        out["list_pressed"] = phone.locator("[data-view=list]").get_attribute("aria-pressed")
        out["rows"] = phone.locator("#view tbody tr").count()
        out["no_overflow"] = bool(
            phone.evaluate("document.documentElement.scrollWidth <= innerWidth")
        )
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        desktop.goto(f"{seeded.base_url}/map")
        desktop.locator("svg[aria-label='Dependency map']").wait_for()
        out["desktop_graph"] = desktop.locator("[data-view=graph]").is_visible()
        browser.close()
    return out


async def test_mobile_map_defaults_to_the_list_and_says_the_graph_needs_room(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _mobile_map(seeded))
    assert out["list_default"] and out["note"] and out["graph_button_hidden"], out
    assert out["list_pressed"] == "true" and int(out["rows"]) >= 1  # type: ignore[call-overload]
    assert out["no_overflow"] and out["desktop_graph"], out


def _mobile_notes(seeded: Seeded, note_id: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{seeded.base_url}/notes")
        phone.locator(".note-row").first.wait_for()
        out["list_only"] = (
            phone.locator("#note-pane").is_hidden() and phone.locator(".notes-side").is_visible()
        )
        phone.locator(".note-row", has_text="Meeting kickoff").click()
        phone.locator("#note-pane .note-title", has_text="Meeting kickoff").wait_for()
        out["reader_only"] = (
            phone.locator(".notes-side").is_hidden() and phone.locator("#note-pane").is_visible()
        )
        out["url_has_note"] = "note=" in phone.url
        phone.get_by_role("button", name="Back to notes").click()
        out["back_to_list"] = (
            phone.locator(".notes-side").is_visible() and phone.locator("#note-pane").is_hidden()
        )
        out["url_cleared"] = phone.url.endswith("/notes")
        phone.goto(f"{seeded.base_url}/notes?note={note_id}")
        phone.locator("#note-pane .note-title").wait_for()
        out["deep_link_reads"] = phone.locator("#note-pane").is_visible()
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        desktop.goto(f"{seeded.base_url}/notes")
        desktop.locator("#note-pane .note-title").wait_for()
        out["desktop_two_pane"] = (
            desktop.locator(".notes-side").is_visible()
            and desktop.locator("#note-pane").is_visible()
        )
        out["desktop_no_back"] = desktop.get_by_role("button", name="Back to notes").is_hidden()
        browser.close()
    return out


async def test_mobile_notes_show_the_list_then_a_full_screen_reader(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(
        title="Meeting kickoff", body="Decisions go here.", is_task=False
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _mobile_notes(seeded, str(note.id)))
    assert all(out.values()), out


def _editor_toolbar(seeded: Seeded, note_id: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes?note={note_id}")
        page.get_by_role("button", name="Edit", exact=True).click()
        area = page.locator("#note-body")
        area.wait_for()
        area.fill("Plan")
        area.evaluate("e => { e.focus(); e.setSelectionRange(e.value.length, e.value.length); }")
        page.get_by_role("button", name="Add a checkbox").click()
        page.keyboard.type("write the draft")
        page.get_by_role("button", name="Add a tag").click()
        page.keyboard.type("q4")
        out["text"] = area.input_value()
        page.get_by_role("button", name="Link to an item or note").click()
        page.keyboard.type("Toolb")
        page.get_by_role("listbox", name="Link to an item or note").wait_for()
        out["picker_opened"] = True
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Save").click()
        page.locator("#note-pane .body input[type=checkbox]").wait_for()
        out["rendered_checkbox"] = page.locator("#note-pane .body input[type=checkbox]").count()
        browser.close()
    return out


async def test_the_note_editor_toolbar_inserts_text_at_the_cursor(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Toolbar note", body="start", is_task=False)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _editor_toolbar(seeded, str(note.id)))
    assert out["text"] == "Plan\n- [ ] write the draft#q4", out
    assert out["picker_opened"] is True and out["rendered_checkbox"] == 1


def _viewer_frame(seeded: Seeded, item_id: str) -> dict[str, object]:
    out: dict[str, object] = {}
    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f"
        b"\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xb0\x06\x00\x00"
        b"\x00\x00IEND\xaeB`\x82"
    )
    import base64

    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(
            f"{seeded.base_url}/api/v1/items/{item_id}/attachments",
            data={"file_name": "dot.png", "content_base64": base64.b64encode(png).decode()},
            headers=H,
        )
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator("[data-att-open]").first.click()
        page.locator("#v-img").wait_for()
        out["frame_border"] = page.locator("#v-img").evaluate(
            "e => getComputedStyle(e).borderTopWidth"
        )
        out["chips"] = page.locator(".v-side kbd").all_inner_texts()
        browser.close()
    return out


async def test_the_attachment_viewer_frames_the_image_and_shows_keys_as_chips(
    seeded: Seeded,
) -> None:
    item = await seeded.svc.add_item(title="Viewer item", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _viewer_frame(seeded, str(item.id)))
    assert out["frame_border"] == "1px" and out["chips"] == ["\u2190", "\u2192", "+", "-", "Esc"]


def _priority_flow(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/tasks")
        page.locator("#list").wait_for()
        page.keyboard.press("c")
        dialog = page.get_by_role("dialog", name="New item")
        dialog.wait_for()
        dialog.get_by_label("Title").fill("Ship report !urgent")
        dialog.locator("#ni-chips .chip", has_text="Priority urgent").wait_for()
        dialog.get_by_role("button", name="Undo priority urgent").click()
        out["undo_keeps_word"] = dialog.locator("#ni-chips").is_hidden()
        page.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        page.keyboard.press("c")
        dialog.wait_for()
        dialog.get_by_label("Title").fill("Plan offsite !soon")
        out["unknown_word_is_not_a_priority"] = dialog.locator("#ni-chips").is_hidden()
        dialog.get_by_label("Title").fill("Ship report !urgent")
        dialog.locator("#ni-chips .chip", has_text="Priority urgent").wait_for()
        dialog.get_by_role("button", name="Create").click()
        page.locator(".toast.show", has_text="Added").wait_for()
        page.locator(".task", has_text="Ship report").locator(".prio-urgent").wait_for()
        out["row_chip"] = (
            page.locator(".task", has_text="Ship report").locator(".prio").inner_text()
        )
        found = page.request.get(
            f"{base}/api/v1/queries/find-items?limit=200", data={}, headers=hdr
        ).json()["items"]
        made = next(i for i in found if i["title"] == "Ship report")
        page.goto(f"{base}/item/{made['id']}")
        sel = page.locator("#prio-sel")
        sel.wait_for()
        out["item_shows"] = sel.input_value()
        sel.select_option("low")
        page.locator(".toast.show", has_text="Priority low").wait_for()
        page.reload()
        page.locator("#prio-sel").wait_for()
        out["persisted"] = page.locator("#prio-sel").input_value()
        page.locator("#prio-sel").select_option("none")
        page.locator(".toast.show", has_text="Priority cleared").wait_for()
        out["cleared"] = (
            page.request.get(f"{base}/api/ui/items/{made['id']}/view", headers=hdr).json()[
                "priority"
            ]
            is None
        )
        browser.close()
    return out


async def test_priority_from_quick_add_to_task_row_to_item_page(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _priority_flow(seeded))
    assert out == {
        "undo_keeps_word": True,
        "unknown_word_is_not_a_priority": True,
        "row_chip": "Urgent",
        "item_shows": "urgent",
        "persisted": "low",
        "cleared": True,
    }


def _today_table_fit(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for name, width in (("phone", 390), ("desktop", 1280)):
            page = browser.new_context(viewport={"width": width, "height": 844}).new_page()
            page.goto(f"{seeded.base_url}/today")
            page.wait_for_selector("#act .row, #act .empty")
            page.wait_for_timeout(500)  # let Today finish loading before the fold is opened
            page.locator("#more-today summary").click()
            page.locator("#proj table").wait_for()
            page.wait_for_timeout(300)  # opening the fold redraws the tables once
            box = page.locator("#proj table").bounding_box()
            assert box is not None
            out[f"{name}_fits"] = box["x"] + box["width"] <= width + 1
            out[f"{name}_columns"] = page.locator("#proj thead th:visible").count()
            out[f"{name}_row"] = page.locator("#proj tbody tr").first.inner_text()
        browser.close()
    return out


async def test_today_project_table_fits_a_phone_and_keeps_all_columns_on_desktop(
    seeded: Seeded,
) -> None:
    await seeded.svc.add_item(title="A task", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today_table_fit(seeded))
    # A phone drops the header row and names the values it keeps; a desktop keeps every column.
    phone_row, desktop_row = str(out.pop("phone_row")), str(out.pop("desktop_row"))
    assert out == {
        "phone_fits": True,
        "phone_columns": 0,
        "desktop_fits": True,
        "desktop_columns": 7,
    }
    assert all(word in phone_row for word in ("Open", "Overdue", "Waiting")), phone_row
    assert "Open" not in desktop_row, desktop_row


def _insights_stack(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for name, width in (("phone", 390), ("desktop", 1280)):
            page = browser.new_context(viewport={"width": width, "height": 844}).new_page()
            page.goto(f"{seeded.base_url}/insights")
            page.locator("#h-flow").wait_for()
            flow = page.locator("#h-flow").bounding_box()
            who = page.get_by_role("heading", name="Who changed things this week").bounding_box()
            assert flow is not None and who is not None
            out[f"{name}_stacked"] = who["y"] > flow["y"] + 40
            out[f"{name}_fits"] = bool(
                page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            )
        browser.close()
    return out


async def test_insights_cards_stack_on_a_phone_and_sit_side_by_side_on_desktop(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _insights_stack(seeded))
    assert out == {
        "phone_stacked": True,
        "phone_fits": True,
        "desktop_stacked": False,
        "desktop_fits": True,
    }


def _archive_phone(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for name, width in (("phone", 390), ("desktop", 1280)):
            page = browser.new_context(viewport={"width": width, "height": 844}).new_page()
            page.goto(f"{seeded.base_url}/archive")
            restore = page.locator("[data-restore]").first
            restore.wait_for()
            box = restore.bounding_box()
            assert box is not None
            out[f"{name}_restore_on_screen"] = box["x"] + box["width"] <= width
            out[f"{name}_columns"] = page.locator("#list thead th:visible").count()
        browser.close()
    return out


async def test_archive_keeps_restore_reachable_on_a_phone_and_all_columns_on_desktop(
    seeded: Seeded,
) -> None:
    gone = await seeded.svc.add_item(title="Archive me", is_task=True)
    await seeded.svc.archive_item(gone.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive_phone(seeded))
    assert out == {
        "phone_restore_on_screen": True,
        "phone_columns": 0,  # no table header on a phone: each value carries its own label
        "desktop_restore_on_screen": True,
        "desktop_columns": 7,
    }


def _dark_pass_layouts(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/sources")
        page.get_by_role("heading", name="Sync rules").wait_for()
        out["rules_outside_table_panel"] = page.evaluate(
            """() => {
              const card = document.getElementById('h-rules').closest('section');
              const table = document.querySelector('#list table');
              return !table.closest('.panel').contains(card);
            }"""
        )
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        phone.goto(f"{seeded.base_url}/insights")
        phone.locator("table.grid-tight").first.wait_for()
        out["insights_table_fits"] = phone.evaluate(
            """() => { const w = document.querySelector('table.grid-tight').parentElement;
              return w.scrollWidth <= w.clientWidth + 1; }"""
        )
        desktop = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        desktop.goto(f"{seeded.base_url}/insights")
        desktop.locator("table.grid-tight").first.wait_for()
        out["desktop_padding_kept"] = desktop.evaluate(
            "getComputedStyle(document.querySelector('table.grid-tight td.num')).paddingLeft"
        )
        browser.close()
    return out


async def test_sources_rules_card_stands_alone_and_the_phone_insights_table_fits(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dark_pass_layouts(seeded))
    assert out == {
        "rules_outside_table_panel": True,
        "insights_table_fits": True,
        "desktop_padding_kept": "12px",
    }
