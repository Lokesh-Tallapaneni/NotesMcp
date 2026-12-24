# ruff: noqa: F811
"""Review (agent changes) and the Inbox (unsorted tasks) in a real browser (design D01)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security.scope import Actor, acting_as  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _flow(seeded: Seeded, ids: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/inbox")
        expect(page.locator("#list .row", has_text="Plumber")).to_be_visible()
        # what does not belong here
        text = page.locator("#list").inner_text()
        out["no_due_task"] = "Due today" not in text and "Dated task" not in text
        out["no_project_task"] = "Filed task" not in text
        out["sidebar"] = {
            "inbox": page.locator('.nav-link[href="/inbox"] .count').inner_text(),
            "review": page.locator('.nav-link[href="/review"] .count').inner_text(),
        }
        # Done, with Undo
        out["selects_in_rows"] = page.locator("#list .row select").count()
        page.locator("#list .row", has_text="Plumber").get_by_role(
            "button", name="Complete: Plumber"
        ).click()
        toast = page.locator(".toast.show", has_text="Completed")
        expect(toast).to_be_visible()
        expect(page.locator("#list .row", has_text="Plumber")).to_have_count(0)
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#list .row", has_text="Plumber")).to_have_count(1)
        # Move to a project
        row = page.locator("#list .row", has_text="Plumber")
        row.get_by_role("button", name="Project: Plumber").click()
        expect(page.locator("#palette-input")).to_have_attribute(
            "placeholder", "Move to which project?"
        )
        page.locator("#palette-list .pal-row", has_text="Home").first.click()
        expect(page.locator("#list .row", has_text="Plumber")).to_have_count(0)
        # Its place goes to the next task, so the keyboard carries on from there.
        expect(page.locator("#list .row", has_text="Electrician")).to_be_focused()
        out["moved"] = page.request.get(
            f"{seeded.base_url}/api/ui/items/{ids['plumber']}/view", headers=HDR
        ).json()["project_name"]
        # Date
        # the keyboard works the list: J lands on the row, D opens the task page's date picker
        page.keyboard.press("j")
        expect(page.locator("#list .row", has_text="Electrician")).to_be_focused()
        page.keyboard.press("d")
        page.get_by_role("dialog", name="Due date").locator(".dp-day.today").click()
        expect(page.locator("#list .row", has_text="Electrician")).to_have_count(0)
        out["scheduled"] = (
            page.request.get(
                f"{seeded.base_url}/api/ui/items/{ids['electrician']}/view", headers=HDR
            ).json()["item"]["due_at"]
            is not None
        )
        # nothing left: Inbox zero, said once by the empty state, not again in the subtitle
        expect(page.locator("#list")).to_contain_text("Inbox zero")
        expect(page.locator("#sub")).to_have_text("")
        browser.close()
    return out


async def test_s04_s05_the_inbox_holds_only_unsorted_tasks_and_each_can_be_placed(
    seeded: Seeded,
) -> None:
    svc = seeded.svc
    # the seeded workspace already has three unsorted tasks; place them out of the way first
    home = await svc.create_project("Home")
    for row in await svc.cache.find_item_rows(
        is_task=True, done=False, no_project=True, has_due=False, limit=50
    ):
        await svc.set_project(str(row["id"]), home.id)
    plumber = await svc.add_item(title="Plumber", is_task=True)
    electrician = await svc.add_item(title="Electrician", is_task=True)
    await svc.add_item(
        title="Dated task", is_task=True, due_at=datetime.now(UTC) + timedelta(days=2)
    )
    await svc.add_item(title="Filed task", is_task=True, project_id=home.id)
    out = await asyncio.to_thread(
        _in_browser_thread,
        lambda: _flow(seeded, {"plumber": str(plumber.id), "electrician": str(electrician.id)}),
    )
    assert out["no_due_task"] and out["no_project_task"]
    assert out["moved"] == "Home" and out["scheduled"] is True
    assert out["selects_in_rows"] == 0


def _phone_inbox(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{seeded.base_url}/inbox")
        row = page.locator("#list .row", has_text="Phone triage").first
        expect(row).to_be_visible()
        place = row.get_by_role("button", name="Date: Phone triage").bounding_box()
        out["date_height"] = place["height"] if place else 0
        title = row.locator("a.title").bounding_box()
        out["title_width"] = title["width"] if title else 0
        row.locator(".row-more").click()
        page.locator("#row-menu [data-pick-action=done]").click()
        expect(page.locator(".toast.show", has_text="Completed")).to_be_visible()
        expect(page.locator("#list .row", has_text="Phone triage")).to_have_count(0)
        out["gone"] = 0
        browser.close()
    return out


async def test_the_phone_inbox_row_keeps_its_title_and_acts_through_one_menu(
    seeded: Seeded,
) -> None:
    await seeded.svc.add_item(title="Phone triage", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _phone_inbox(seeded))
    # The row also keeps 60 px clear of the + button (test_fab_clearance), so the title is the rest.
    assert out["date_height"] >= 44 and out["title_width"] > 190
    assert out["gone"] == 0


def _review(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        expect(page.locator("#list .row").first).to_be_visible()
        out["rows"] = page.locator("#list .row").count()
        out["button"] = page.locator("#mark-all-read").inner_text()
        out["has_tabs"] = page.locator("#tabs").count()
        out["sidebar_review"] = page.locator('.nav-link[href="/review"] .count').inner_text()
        out["inbox_has_agent_rows"] = False
        page.goto(f"{seeded.base_url}/inbox")
        page.wait_for_selector("#list")
        out["inbox_has_agent_rows"] = page.locator("#list [data-change]").count() > 0
        browser.close()
    return out


async def test_s03_s06_review_lists_only_agent_changes_with_a_counted_keep_all(
    seeded: Seeded,
) -> None:
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await seeded.svc.add_item(title="By an agent one", is_task=True)
        await seeded.svc.add_item(title="By an agent two", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _review(seeded))
    assert out["rows"] == 2 and out["button"] == "Keep 2 changes" and out["has_tabs"] == 0
    assert out["sidebar_review"] == "2" and out["inbox_has_agent_rows"] is False


def _keep_all_while_an_agent_works(seeded: Seeded, late: Any) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        expect(page.locator("#mark-all-read")).to_have_text("Keep 2 changes")
        late()  # an agent changes something after the list loaded
        requests: list[str] = []
        page.on("request", lambda r: requests.append(r.url) if r.method == "POST" else None)
        page.locator("#mark-all-read").click()
        expect(page.locator(".toast.show", has_text="2 changes")).to_be_visible()
        expect(page.locator("#list .row", has_text="Arrived later")).to_be_visible()
        # The kept rows leave with their exit motion.
        expect(page.locator("#list .row")).to_have_count(1)
        posts = [u.split("/api/v1")[-1] for u in requests]
        out = {"posts": posts, "rows": page.locator("#list .row").count()}
        browser.close()
    return out


async def test_keep_all_is_one_request_and_never_keeps_a_change_it_did_not_show(
    seeded: Seeded,
) -> None:
    agent = Actor(prefix="nmk_a", label="claude-laptop", scope="write")
    with acting_as(agent):
        await seeded.svc.add_item(title="Seen one", is_task=True)
        await seeded.svc.add_item(title="Seen two", is_task=True)
    loop = asyncio.get_running_loop()

    def late() -> None:
        async def add() -> None:
            with acting_as(agent):
                await seeded.svc.add_item(title="Arrived later", is_task=True)

        asyncio.run_coroutine_threadsafe(add(), loop).result(10)

    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _keep_all_while_an_agent_works(seeded, late)
    )
    assert out["posts"] == ["/changes/accept-all"], out
    assert out["rows"] == 1, out


def _pages_with_a_bad_change(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for path in ("review", "activity"):
            page.goto(f"{seeded.base_url}/{path}")
            row = page.locator("#list .row", has_text="Due date changed")
            expect(row.first).to_be_visible()
            out[path] = page.locator("#list .row").count()
        out["errors"] = errors
        browser.close()
    return out


async def test_one_change_whose_date_is_not_a_date_does_not_blank_review_or_activity(
    seeded: Seeded,
) -> None:
    # The old scale seed's values ("new", false) stopped both pages at "Invalid time value".
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await seeded.svc.add_item(title="Fine change", is_task=True)
        odd = await seeded.svc.add_item(title="Odd change", is_task=True)
    conn = seeded.svc.cache._require_conn()
    bad = '{"due_at": [null, "new"]}'
    await conn.execute(
        "UPDATE item_changes SET op = 'set_due', diff = ? WHERE item_id = ?", (bad, str(odd.id))
    )
    await conn.commit()
    out = await asyncio.to_thread(_in_browser_thread, lambda: _pages_with_a_bad_change(seeded))
    assert out["review"] >= 2 and out["activity"] >= 2 and out["errors"] == []
