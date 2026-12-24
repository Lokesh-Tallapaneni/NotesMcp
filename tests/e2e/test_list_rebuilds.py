# ruff: noqa: E501, F811
"""A key press in a list moves a highlight; it does not rebuild every row (frontend review 5, 11, 12)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

MARK = "(rows) => rows.forEach((r) => { r.__kept = true; })"
SURVIVORS = "(rows) => rows.filter((r) => r.__kept).length"


def _page(pw: Any, url: str) -> Any:
    browser = _launch(pw)
    page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    page.goto(url)
    return page


def _tasks_keys(seeded: Seeded) -> dict[str, int]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        before = page.locator(".task[data-id]").count()
        page.eval_on_selector_all(".task[data-id]", MARK)
        page.keyboard.press("j")
        page.keyboard.press("j")
        page.keyboard.press("k")
        page.wait_for_timeout(300)
        kept = page.eval_on_selector_all(".task[data-id]", SURVIVORS)
        return {"rows": before, "kept": kept}


def _palette_keys(seeded: Seeded) -> dict[str, int]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        page.keyboard.press("Control+k")
        page.wait_for_selector("#palette-list .pal-row")
        rows = page.locator("#palette-list .pal-row").count()
        page.eval_on_selector_all("#palette-list .pal-row", MARK)
        page.keyboard.press("ArrowDown")
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(200)
        kept = page.eval_on_selector_all("#palette-list .pal-row", SURVIVORS)
        return {"rows": rows, "kept": kept}


def _notes_filter(seeded: Seeded) -> dict[str, int]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/notes")
        page.wait_for_selector(".note-row")
        page.eval_on_selector_all(".note-row", MARK)
        page.locator("#filter").fill("alpha")
        page.wait_for_timeout(500)
        rows = page.locator(".note-row").count()
        kept = page.eval_on_selector_all(".note-row", SURVIVORS)
        return {"rows": rows, "kept": kept}


async def _tasks(seeded: Seeded) -> None:
    for n in range(6):
        await seeded.svc.add_item(title=f"task {n}", is_task=True)


async def test_moving_the_task_cursor_does_not_rebuild_the_rows(seeded: Seeded) -> None:
    await _tasks(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks_keys(seeded))
    # Only the two rows whose highlight changed are replaced; the others are the same elements.
    assert out["rows"] >= 6 and out["kept"] >= out["rows"] - 2, out


async def test_arrowing_through_the_palette_does_not_rebuild_the_rows(seeded: Seeded) -> None:
    await _tasks(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _palette_keys(seeded))
    assert out["rows"] >= 3 and out["kept"] == out["rows"], out


async def test_filtering_notes_keeps_the_rows_that_still_match(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="alpha note", is_task=False, body="one")
    for n in range(5):
        await seeded.svc.add_item(title=f"other {n}", is_task=False, body="x")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _notes_filter(seeded))
    assert out["rows"] >= 1 and out["kept"] == out["rows"], out


def _sources_on_a_phone(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        fake = {
            "next_cursor": None,
            "limit": 2,
            "total": 3,
            "items": [
                {"name": "github", "is_remote": True, "state": "not_configured"},
                {
                    "name": "notion",
                    "is_remote": True,
                    "state": "failing",
                    "error": "boom",
                },
            ],
        }
        page.route(
            "**/api/v1/sources",
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=json.dumps(fake)
            ),
        )
        page.goto(f"{seeded.base_url}/sources")
        page.wait_for_selector(".source-row")
        buttons = page.locator("#list .btn")
        out = {"buttons": buttons.count(), "visible": sum(b.is_visible() for b in buttons.all())}
        browser.close()
    return out


async def test_the_sources_page_keeps_its_action_buttons_on_a_phone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sources_on_a_phone(seeded))
    assert out["buttons"] >= 1 and out["visible"] == out["buttons"], out


FOCUS_TARGETS = {
    "/inbox": ".row button, .row a",
    "/archive": "tbody input[type=checkbox]",
    "/today": ".row a.title",
    "/tasks": ".task[data-id]",
    "/notes": ".note-row",
}


def _focus_survives_a_refresh(seeded: Seeded, path: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}{path}")
        page.wait_for_timeout(1200)
        target = page.locator(FOCUS_TARGETS[path]).first
        if target.count() == 0:
            return {"found": False}
        target.focus()
        page.evaluate("document.activeElement.__same = true")
        page.evaluate("NM.live.refreshAll()")
        page.wait_for_timeout(1500)
        return {"found": True, "same": page.evaluate("!!document.activeElement.__same")}


@pytest.mark.parametrize("path", list(FOCUS_TARGETS))
async def test_a_background_refresh_leaves_the_focused_control_alone(
    seeded: Seeded, path: str
) -> None:
    for n in range(4):
        due = datetime.now(UTC) - timedelta(hours=1) if path == "/today" else None
        item = await seeded.svc.add_item(title=f"focus {n}", is_task=True, due_at=due)
        if path == "/archive":
            await seeded.svc.archive_item(item.id)
    await seeded.svc.add_item(title="a note", is_task=False, body="x")
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _focus_survives_a_refresh(seeded, path)
    )
    assert out["found"] and out["same"], out


def _menus(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1000, "height": 700}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        row = page.locator(".task[data-id]").first
        row.click(button="right")
        page.wait_for_selector("#row-menu")
        page.keyboard.press("ArrowDown")
        out["arrowed"] = page.evaluate("document.activeElement.getAttribute('data-row-act')")
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        out["menu_gone"] = page.locator("#row-menu").count() == 0
        out["focus_after_escape"] = page.evaluate(
            "document.activeElement === document.body ? 'body' : document.activeElement.className"
        )
        page.set_viewport_size({"width": 1000, "height": 140})
        page.evaluate("(() => { NM.pickSnooze(document.querySelector('.task')); })()")
        page.wait_for_selector("#snooze-menu")
        out["snooze_top"] = page.evaluate(
            "parseFloat(document.getElementById('snooze-menu').style.top)"
        )
        browser.close()
    return out


async def test_menus_return_focus_and_stay_on_screen(seeded: Seeded) -> None:
    await _tasks(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _menus(seeded))
    assert out["menu_gone"] and out["arrowed"] and out["focus_after_escape"] != "body", out
    assert out["snooze_top"] >= 8, out


def _retry_after_a_failed_load(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        fail = {"on": True}

        def maybe_fail(route: Any) -> None:
            if fail["on"]:
                route.fulfill(
                    status=500, content_type="application/json", body='{"message": "down"}'
                )
            else:
                route.continue_()

        page.route("**/api/ui/tasks/view*", maybe_fail)
        page.goto(f"{seeded.base_url}/tasks")
        page.get_by_role("button", name="Retry").wait_for()
        out = {"message": page.locator(".load-failed").inner_text()}
        fail["on"] = False
        page.get_by_role("button", name="Retry").click()
        page.wait_for_selector(".task[data-id]")
        out["rows"] = page.locator(".task[data-id]").count()
        browser.close()
    return out


async def test_a_failed_list_offers_retry_that_loads_it(seeded: Seeded) -> None:
    await _tasks(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _retry_after_a_failed_load(seeded))
    assert "Could not load tasks" in out["message"] and out["rows"] >= 6, out


J_K_PAGES = {
    "/today": ".row",
    "/archive": "tbody tr",
    "/notes": ".note-row",
}


def _walk_with_j_and_k(seeded: Seeded, path: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}{path}")
        page.wait_for_timeout(1200)
        rows = page.locator(f"#main {J_K_PAGES[path]}")
        total = rows.count()
        where = (
            "(() => { var a = document.activeElement; var rs = Array.from(document.querySelectorAll("
            f"'#main {J_K_PAGES[path]}')); return rs.findIndex(function (r) {{ return r === a || r.contains(a); }}); }})()"
        )
        page.locator("body").press("j")
        first = page.evaluate(where)
        page.locator("body").press("j")
        second = page.evaluate(where)
        page.locator("body").press("k")
        back = page.evaluate(where)
        return {"rows": total, "first": first, "second": second, "back": back}


@pytest.mark.parametrize("path", list(J_K_PAGES))
async def test_j_and_k_move_between_rows_on_every_list_page(seeded: Seeded, path: str) -> None:
    for n in range(4):
        due = datetime.now(UTC) - timedelta(hours=1) if path == "/today" else None
        item = await seeded.svc.add_item(title=f"walk {n}", is_task=True, due_at=due)
        if path == "/archive":
            await seeded.svc.archive_item(item.id)
    for n in range(4):
        await seeded.svc.add_item(title=f"a note {n}", is_task=False, body="x")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _walk_with_j_and_k(seeded, path))
    assert out["rows"] >= 2, out
    assert (out["first"], out["second"], out["back"]) == (0, 1, 0), out


_PAGES_THAT_LOAD = ["/today", "/inbox", "/review", "/tasks", "/upcoming", "/archive", "/activity",
                    "/projects", "/tags", "/agents", "/tree", "/map"]  # fmt: skip


def _a_failed_page(seeded: Seeded, path: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        fail = {"on": True}

        def maybe_fail(route: Any) -> None:
            reads = route.request.method == "GET" and "/api/v1/nav" not in route.request.url
            if fail["on"] and reads:
                route.fulfill(
                    status=500, content_type="application/json", body='{"message": "down"}'
                )
            else:
                route.continue_()

        page.route("**/api/**", maybe_fail)
        page.goto(f"{seeded.base_url}{path}")
        page.get_by_role("button", name="Retry").first.wait_for(timeout=10_000)
        page.wait_for_timeout(300)
        main = page.locator("main")
        out: dict[str, Any] = {
            "loading": main.get_by_text("Loading…", exact=True).count(),
            "sub": page.locator(".page-sub").first.inner_text()
            if page.locator(".page-sub").count()
            else "",
            "message": page.locator(".load-failed").first.inner_text(),
        }
        fail["on"] = False
        page.get_by_role("button", name="Retry").first.click()
        page.wait_for_function("() => !document.querySelector('.load-failed')", timeout=10_000)
        out["recovered"] = True
        browser.close()
        return out


@pytest.mark.parametrize("path", _PAGES_THAT_LOAD)
async def test_a_failed_load_says_so_once_and_retry_recovers(seeded: Seeded, path: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _a_failed_page(seeded, path))
    assert out["loading"] == 0, out
    assert out["sub"] != "Loading…", out
    assert out["message"].startswith("Could not load"), out
    assert out["recovered"] is True


def _open_a_tag(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/tags")
        link = page.get_by_role("link", name="#q4-launch")
        link.wait_for()
        link.click()
        page.wait_for_url("**/search?**")
        page.get_by_text("Tagged for launch").first.wait_for()
        out = {"url": page.url}
        browser.close()
        return out


async def test_a_tag_opens_the_items_that_carry_it(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Tagged for launch", is_task=True, tags=["q4-launch"])
    out = await asyncio.to_thread(_in_browser_thread, lambda: _open_a_tag(seeded))
    assert out["url"].endswith("/search?q=%23q4-launch")


def _one_source_pages(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator(".task[data-id]").first.wait_for()
        out: dict[str, Any] = {
            "data_sources": page.evaluate("document.body.dataset.sources"),
            "src_tags": page.locator("#main .src-tag:visible").count(),
        }
        page.locator("#open-filter").click()
        page.locator("#sheet-body").wait_for()
        out["sheet_heads"] = page.locator("#sheet-body h3").all_inner_texts()
        page.goto(f"{seeded.base_url}/projects")
        page.wait_for_load_state("networkidle")
        out["group_shown"] = page.locator("#proj-group").is_visible()
        browser.close()
        return out


async def test_with_one_connected_source_nothing_offers_a_source_choice(seeded: Seeded) -> None:
    await seeded.svc.create_project("Solo")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _one_source_pages(seeded))
    assert out["data_sources"] == "local"
    assert out["src_tags"] == 0
    assert "Source" not in out["sheet_heads"]
    assert out["group_shown"] is False


def _tasks_cursor_marks(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        page = _page(pw, f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        page.eval_on_selector_all(".task[data-id]", MARK)
        ids = page.eval_on_selector_all(".task[data-id]", "(rows) => rows.map((r) => r.dataset.id)")
        page.keyboard.press("j")
        page.keyboard.press("Space")
        for key in ("j", "j", "k"):
            page.keyboard.press(key)
        page.wait_for_timeout(300)
        current = page.eval_on_selector_all(
            '.task[aria-current="true"]', "(rows) => rows.map((r) => r.dataset.id)"
        )
        peeked = page.locator("#peek h2").inner_text()
        return {
            "rows": len(ids),
            "kept": page.eval_on_selector_all(".task[data-id]", SURVIVORS),
            "current": current,
            "second": ids[1],
            "peeked": peeked,
        }


async def test_the_task_cursor_only_moves_its_mark_and_the_peek_follows(seeded: Seeded) -> None:
    await _tasks(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks_cursor_marks(seeded))
    # J, J, J, K lands on the second row: one row carries the mark, and no row was rebuilt.
    assert out["current"] == [out["second"]], out
    assert out["kept"] == out["rows"], out
    assert out["peeked"].strip() != "", out
