"""Browser smoke check: every page loads without console/CSP errors, in both themes and at 390px.

Needs Playwright with Chromium (``uv run playwright install chromium``); skipped otherwise.
Run with ``uv run pytest tests/e2e`` (or ``-m e2e``). The browser runs in a worker thread so the
in-process server keeps its event loop.
"""

from __future__ import annotations

import asyncio
import base64
import re
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.services.catalog import item_can  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e._item_props import show_property  # noqa: E402
from tests.e2e._tasks_menus import open_filter, pick  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e

_IGNORED_ERRORS = ("favicon.ico",)


@dataclass(frozen=True)
class Seeded:
    base_url: str
    note_id: str
    svc: Any = None


@pytest.fixture
async def seeded() -> AsyncIterator[Seeded]:
    svc = await _build_aggregator()
    epic = await svc.add_item(title="Launch epic", is_task=True)
    first = await svc.add_item(
        title="Write spec", body="## Plan\n\n- [ ] draft\n- [x] outline\n", is_task=True
    )
    second = await svc.add_item(
        title="Ship it", body="See [[Write spec]] and [[Missing note]].", is_task=True
    )
    await svc.set_parent(first.id, epic.id)
    await svc.set_parent(second.id, epic.id)
    await svc.add_dependency(first.id, second.id)
    async with LiveServer(create_app(service=svc)) as server:
        yield Seeded(base_url=f"http://{server.authority}", note_id=str(second.id), svc=svc)


T = TypeVar("T")


def _in_browser_thread(fn: Callable[[], T]) -> T:
    """Run ``fn`` where Playwright can spawn its driver.

    The app pins the Selector loop on Windows (psycopg), which cannot start subprocesses; swap in
    the Proactor policy just for the loop Playwright creates, then restore it.
    """
    previous = asyncio.get_event_loop_policy()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    try:
        return fn()
    finally:
        asyncio.set_event_loop_policy(previous)


def _launch(playwright: sync_api.Playwright) -> sync_api.Browser:
    try:
        return playwright.chromium.launch()
    except Exception as exc:  # pragma: no cover - environment without a browser
        pytest.skip(f"Chromium not installed: {exc}")


def _pages(note_id: str) -> list[str]:
    return [
        "/today",
        "/tasks",
        "/inbox",
        "/welcome",
        "/search?q=Write",
        "/notes",
        "/upcoming",
        "/archive",
        "/insights",
        "/dashboard",
        "/console?scope=ready",
        "/projects",
        "/tags",
        "/sources",
        "/agents",
        "/activity",
        "/tree",
        "/map",
        f"/item/{note_id}",
        "/settings/login",
    ]


def _check_pages(seeded: Seeded, theme: str, width: int) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    overflowing: list[str] = []
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.add_init_script(f"localStorage.setItem('nm-theme', '{theme}')")
        page = context.new_page()
        page.on("pageerror", lambda exc: problems.append(f"pageerror on {page.url}: {exc}"))

        def on_console(msg: sync_api.ConsoleMessage) -> None:
            url = msg.location.get("url") or ""
            if msg.type == "error" and not any(i in url for i in _IGNORED_ERRORS):
                problems.append(f"console error: {msg.text} @ {url}")

        page.on("console", on_console)
        for path in _pages(seeded.note_id):
            page.goto(f"{seeded.base_url}{path}", wait_until="load")
            page.wait_for_timeout(150)
            assert page.evaluate("document.documentElement.dataset.theme") == theme
            if width <= 480:
                over = page.evaluate(
                    "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                )
                if over > 0:
                    overflowing.append(f"{path} (+{over}px)")
        browser.close()
    return problems, overflowing


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("width", [1280, 390])
async def test_every_page_loads_clean(seeded: Seeded, theme: str, width: int) -> None:
    problems, overflowing = await asyncio.to_thread(
        _in_browser_thread, lambda: _check_pages(seeded, theme, width)
    )
    assert not problems, "\n".join(problems)
    assert not overflowing, f"horizontal scroll at {width}px: {overflowing}"


def _edit_note(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{seeded.note_id}")
        page.wait_for_selector("#body-view a.wikilink")
        out["resolved"] = page.locator("a.wikilink").count()
        out["unresolved"] = page.locator(".wikilink.unresolved").count()
        page.locator("#title").fill("Ship it now")
        page.locator("#title").press("Tab")
        expect(page.locator("#saved")).to_have_text("Title saved")
        out["toast"] = page.locator("#saved").inner_text()
        page.locator("#body-view.editable").focus()
        page.keyboard.press("Enter")
        page.locator("#body-text").fill("Edited body with [[Write spec]].")
        page.locator("#body-text").press("Escape")
        page.locator("#body-view").filter(has_text="Edited body").wait_for()
        page.reload()
        page.wait_for_selector("#title:not([disabled])")
        out["title"] = page.locator("#title").input_value()
        out["body"] = page.locator("#body-view").inner_text()
        browser.close()
    return out


async def test_note_editing_and_wikilinks_work_in_a_browser(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _edit_note(seeded))
    assert (out["resolved"], out["unresolved"]) == (1, 1)
    assert "Title saved" in str(out["toast"])
    assert out["title"] == "Ship it now"
    assert "Edited body" in str(out["body"])


def _inspect_graph(seeded: Seeded) -> dict[str, object]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/map")
        page.wait_for_selector("svg[aria-label='Dependency map']")
        svg = "svg[aria-label='Dependency map']"
        out: dict[str, object] = {
            "boxes": page.locator(f"{svg} rect").count(),
            "arrows": page.locator(f"{svg} path[marker-end]").count(),
            "hot_arrows": page.locator(f"{svg} path[stroke='var(--signal)']").count(),
            "banner": page.get_by_text("Longest wait").first.inner_text(),
            "headings": page.locator(f"{svg} text.map-head").count(),
        }
        page.goto(f"{seeded.base_url}/tree")
        page.wait_for_selector("[data-toggle]")
        # The children of an open row come in a second request.
        sync_api.expect(page.locator("#view tbody tr")).to_have_count(3)
        out["headers"] = page.locator("#view th").all_inner_texts()
        out["expanded_rows"] = page.locator("#view tbody tr").count()
        out["progress"] = page.locator("#view tbody tr").first.locator("span.nums").inner_text()
        page.get_by_role("button", name="More tree actions").click()
        page.get_by_role("menuitem", name="Collapse all").click()
        out["collapsed_rows"] = page.locator("#view tbody tr").count()
        page.get_by_role("button", name="More tree actions").click()
        page.get_by_role("menuitem", name="Expand all").click()
        # The Tree reads each open level again from the server with the filter.
        with page.expect_response(lambda r: "attention=true&parent_id" in r.url):
            page.get_by_role("button", name="Needs attention").click()
        page.wait_for_timeout(150)
        out["attention_rows"] = page.locator("#view tbody tr").count()
        out["attention_titles"] = page.locator("#view tbody a.title").all_inner_texts()
        browser.close()
    return out


async def test_map_and_tree_draw_hierarchy_and_dependencies(seeded: Seeded) -> None:
    seen = await asyncio.to_thread(_in_browser_thread, lambda: _inspect_graph(seeded))
    assert seen["boxes"] == 2 and seen["arrows"] == 1 and seen["hot_arrows"] == 1
    assert str(seen["banner"]).startswith("Longest wait") and seen["headings"] >= 1
    assert seen["headers"] == ["Work item", "Progress", "Due", "Waits on · holds up"]
    assert seen["expanded_rows"] == 3 and seen["collapsed_rows"] == 1
    assert "0 / 2" in str(seen["progress"])
    assert seen["attention_rows"] == 2
    assert seen["attention_titles"] == ["Launch epic", "Ship it"]


def _tasks_flow(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["rows"] = page.locator(".task[data-id]").count()
        out["waiting_tab"] = page.get_by_role("tab", name="Waiting").inner_text()
        out["bulk_hidden"] = page.locator("#bulk").is_hidden()
        pick(page.locator(".task[data-id]").first)
        out["bulk_visible"] = page.locator("#bulk").is_visible()
        page.locator("[data-bulk=done]").click()
        page.wait_for_selector(".toast.show")
        out["rows_after_complete"] = page.locator(".task[data-id]").count()
        page.locator(".toast .btn").click()
        page.wait_for_timeout(700)
        out["rows_after_undo"] = page.locator(".task[data-id]").count()
        page.fill("#filter", "no-such-task")
        out["empty"] = page.locator("#list .empty").inner_text()
        browser.close()
    return out


async def test_tasks_page_selects_completes_and_undoes_without_reloading(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks_flow(seeded))
    assert out["rows"] == 3
    assert "Waiting" in str(out["waiting_tab"])
    assert out["bulk_hidden"] is True and out["bulk_visible"] is True
    assert out["rows_after_complete"] == 2
    assert out["rows_after_undo"] == 3
    assert "Nothing matches" in str(out["empty"])


def _admin_pages(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        page.locator("#proj-seg button").nth(1).wait_for()
        out["segments"] = page.locator("#proj-seg button").all_inner_texts()
        page.locator("#proj-seg button").nth(1).click()
        page.locator("#list .empty").filter(has_text="Nothing archived").wait_for()
        out["archived_empty"] = page.locator("#list .empty").inner_text()
        page.goto(f"{seeded.base_url}/sources")
        yours = page.get_by_role("list", name="Your sources")
        yours.wait_for()
        out["yours"] = yours.inner_text()
        browser.close()
    return out


async def test_projects_and_sources_show_their_lists(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _admin_pages(seeded))
    assert [s.split()[0] for s in out["segments"]] == ["Active", "Archived"]
    assert "Nothing archived" in str(out["archived_empty"])
    assert "Local notes" in str(out["yours"]) and "Kept on this server" in str(out["yours"])


def _archive_bulk_restore(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title in ("Old A", "Old B"):
            made = page.request.post(
                f"{seeded.base_url}/api/v1/items", data={"title": title}, headers=hdr
            ).json()["id"]
            page.request.patch(
                f"{seeded.base_url}/api/v1/items/{made}", data={"archived": True}, headers=hdr
            )
        page.goto(f"{seeded.base_url}/archive")
        page.locator("#list table").wait_for()
        out["bar_hidden_initially"] = not page.locator("#bulk").is_visible()
        out["headers"] = page.locator("#list th").all_inner_texts()
        page.get_by_label("Select Old A").check()
        page.get_by_label("Select Old B").check()
        out["bar_text"] = page.locator("#bulk").inner_text()
        page.get_by_role("button", name="Restore", exact=True).first.click()
        page.locator("#list .empty").wait_for()
        out["after"] = page.locator("#list .empty").inner_text()
        browser.close()
    return out


async def test_archive_selects_and_restores_in_bulk(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive_bulk_restore(seeded))
    assert out["bar_hidden_initially"] is True
    assert out["headers"] == ["", "Item", "Archived by", "When", "Source", "Removed in", ""]
    assert "2 selected" in str(out["bar_text"])
    assert out["after"].startswith("Nothing archived") and "." not in out["after"].split("\n")[0]


def _calendar(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    soon = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    late = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        page.locator(".cal-grid").wait_for()
        out["empty_banner"] = page.locator(".od-line").count()
        for title, due in (("Due soon", soon), ("Way late", late)):
            made = page.request.post(
                f"{seeded.base_url}/api/v1/items",
                data={"title": title, "is_task": True},
                headers=hdr,
            ).json()["id"]
            page.request.patch(
                f"{seeded.base_url}/api/v1/items/{made}", data={"due": due}, headers=hdr
            )
        page.reload()
        page.locator(".od-line").wait_for()
        out["banner"] = page.locator(".od-line").inner_text()
        out["chip"] = page.get_by_role("link", name="Due soon").first.is_visible()
        page.get_by_role("button", name="Agenda").click()
        page.locator(".ag-date").first.wait_for()
        out["agenda_has_grid"] = page.locator(".cal-grid").count()
        out["agenda_row"] = page.locator(".row", has_text="Due soon").count() > 0
        page.get_by_role("button", name="Week").click()
        page.locator(".cal-cell").first.wait_for()
        out["week_cells"] = page.locator(".cal-cell").count()
        browser.close()
    return out


async def test_upcoming_calendar_shows_tasks_overdue_banner_and_modes(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _calendar(seeded))
    assert out["empty_banner"] == 0
    assert "1 overdue" in str(out["banner"]) and "Today" in str(out["banner"])
    assert out["chip"] is True and out["agenda_has_grid"] == 0 and out["agenda_row"] is True
    assert out["week_cells"] == 7


def _notes_pane(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes")
        page.locator("#note-pane .empty").wait_for()
        out["empty_list"] = page.locator("#note-list .empty").inner_text()
        for title, body in (("Kickoff", "## Decisions\n\nShip it"), ("Reading list", "Deep Work")):
            page.request.post(
                f"{seeded.base_url}/api/v1/items", data={"title": title, "body": body}, headers=hdr
            )
        page.reload()
        page.locator(".note-title").wait_for()
        out["first_open"] = page.locator(".note-title").inner_text()
        page.get_by_role("button", name="Kickoff").click()
        page.locator(".note-title", has_text="Kickoff").wait_for()
        out["rendered_heading"] = page.locator("#note-pane .body h3").inner_text()
        out["url"] = page.url
        page.get_by_label("Search notes").fill("zzz")
        out["no_match"] = page.locator("#note-list .empty").inner_text()
        out["still_open"] = page.locator(".note-title").inner_text()
        page.get_by_label("Search notes").fill("deep")
        page.locator(".note-row").first.wait_for()  # the list redraws a moment after the last key
        out["filtered"] = page.locator(".note-row").count()
        browser.close()
    return out


async def test_notes_page_lists_reads_and_filters_in_place(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _notes_pane(seeded))
    assert out["empty_list"] == "No notes yet. Press C to write one."
    assert out["rendered_heading"] == "Decisions" and "note=" in str(out["url"])
    assert out["no_match"] == "No matches." and out["filtered"] == 1
    assert out["still_open"] == "Kickoff"


_PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _attachment_flow(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{seeded.note_id}")
        page.get_by_role("button", name="Add property").wait_for()
        out["empty_hidden"] = page.locator("#attachments").is_hidden()
        files = [
            {"name": "shot.png", "mimeType": "image/png", "buffer": _PIXEL},
            {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"hello"},
        ]
        page.set_input_files("#att-file", files)
        page.locator(".att-name", has_text="notes.txt").wait_for()
        out["names"] = page.locator(".att-name").all_inner_texts()
        out["thumb_is_image"] = page.locator(".att-open img").count()
        page.get_by_role("button", name="Open shot.png").click()
        page.get_by_role("dialog").wait_for()
        out["viewer_title"] = page.locator(".v-bar b").inner_text()
        out["counter"] = page.locator(".v-bar .v-dim").first.inner_text()
        page.get_by_label("Zoom in").click()
        out["zoom"] = page.locator(".v-actions .v-dim").inner_text()
        page.keyboard.press("ArrowRight")
        out["second"] = page.locator(".v-bar b").inner_text()
        page.locator("#v-text", has_text="hello").wait_for()
        out["text_preview"] = page.locator("#v-text").inner_text()
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_have_count(0)  # the viewer fades out first
        out["closed"] = page.get_by_role("dialog").count()
        out["focus_back"] = page.evaluate("document.activeElement.getAttribute('data-att-open')")
        page.get_by_role("button", name="Remove shot.png").click()
        out["asks_first"] = page.locator(".att-name").count()
        page.locator("[data-att-del]").click()
        page.locator(".att").nth(1).wait_for(state="detached")
        out["toast"] = page.locator(".toast.show").last.inner_text()
        out["after_remove"] = page.locator(".att-name").all_inner_texts()
        browser.close()
    return out


async def test_item_attachments_upload_view_navigate_and_remove(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _attachment_flow(seeded))
    assert out["empty_hidden"] is True
    assert out["names"] == ["shot.png", "notes.txt"] and out["thumb_is_image"] == 1
    assert out["viewer_title"] == "shot.png" and out["counter"] == "1 of 2"
    assert out["zoom"] == "125%"
    assert out["second"] == "notes.txt" and out["text_preview"] == "hello"
    assert out["closed"] == 0 and out["focus_back"] == "0"
    assert out["asks_first"] == 2
    assert out["after_remove"] == ["notes.txt"] and "Removed: shot.png" in str(out["toast"])


def _search_and_palette(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title, task in (
            ("Payments API contract", True),
            ("Payment provider comparison", False),
        ):
            page.request.post(
                f"{seeded.base_url}/api/v1/items",
                data={"title": title, "is_task": task},
                headers=hdr,
            )
        page.goto(f"{seeded.base_url}/search?q=payment")
        page.locator(".top-hit .meta", has_text="Top result").wait_for()
        out["chips"] = [
            c.split("\n")[0] for c in page.locator("[data-search-in]").all_inner_texts()
        ]
        out["sections"] = page.locator("#list h2.h2").all_inner_texts()
        page.locator("[data-search-in=notes]").click()
        out["notes_only"] = page.locator("a.title").all_inner_texts()
        page.goto(f"{seeded.base_url}/search?q=zzzzqq")
        page.locator("#list .empty").wait_for()
        out["empty"] = page.locator("#list .empty").inner_text()
        page.goto(f"{seeded.base_url}/today")
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("pay")
        page.locator(".pal-group", has_text="Top result").wait_for()
        out["groups"] = page.locator(".pal-group").all_inner_texts()
        out["first_row"] = page.locator(".pal-row").first.inner_text()
        page.locator("#palette-preview b").wait_for()
        out["preview"] = page.locator("#palette-preview b").inner_text()
        page.keyboard.press("Escape")
        page.locator("#palette").wait_for(state="hidden")
        out["closed"] = page.locator("#palette").is_visible()
        browser.close()
    return out


async def test_search_page_groups_filters_and_the_palette_previews(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _search_and_palette(seeded))
    chips = [str(c).rstrip("0123456789 ") for c in out["chips"]]  # type: ignore[union-attr]
    assert chips == ["Everything", "Tasks", "Notes"]
    assert len(out["sections"]) == 1  # type: ignore[arg-type]
    assert out["notes_only"] == ["Payment provider comparison"]
    assert "No matches" in str(out["empty"])
    # One "Pay..." item is the top result and the other sits under its kind; which one ranks first
    # is the engine's call (bm25 on SQLite, ts_rank on Postgres).
    groups = list(out["groups"])  # type: ignore[call-overload]
    assert "Top result" in groups and ("Items" in groups) != ("Notes" in groups), groups
    assert str(out["first_row"]).startswith(str(out["preview"])) and out["closed"] is False


def _mobile_chrome(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        phone.goto(f"{seeded.base_url}/tasks")
        phone.locator(".tabbar").wait_for()
        out["tabs"] = phone.locator(
            ".tabbar a:not([hidden]) span:not(.count):not(.sr-only)"
        ).all_inner_texts()
        out["current"] = phone.locator(".tabbar a[aria-current=page]").inner_text().split("\n")[0]
        out["fab"] = phone.locator(".fab").is_visible()
        phone.locator(".fab").click()
        out["quick_add"] = phone.get_by_role("dialog").first.is_visible()
        phone.keyboard.press("Escape")
        phone.get_by_role("button", name="Menu").click()
        out["menu_opens"] = phone.locator("#side.open").count() == 1
        out["menu_review_badge"] = phone.locator("#tab-menu .count").inner_text()
        phone.keyboard.press("Escape")
        phone.get_by_role("navigation", name="Quick navigation").get_by_role(
            "link", name="Inbox"
        ).click()
        phone.wait_for_url("**/inbox")
        out["after_nav"] = phone.url.rsplit("/", 1)[-1]
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        desktop.goto(f"{seeded.base_url}/tasks")
        desktop.locator(".side").wait_for()
        out["desktop_tabbar"] = desktop.locator(".tabbar").is_visible()
        out["desktop_fab"] = desktop.locator(".fab").is_visible()
        browser.close()
    return out


async def test_phones_get_a_tab_bar_and_add_button_desktops_do_not(seeded: Seeded) -> None:
    from notesmcp.security.scope import Actor, acting_as

    with acting_as(Actor(prefix="nmk_t", label="tab-agent", scope="write")):
        await seeded.svc.add_item(title="Agent made this", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _mobile_chrome(seeded))
    assert out["tabs"] == ["Today", "Inbox", "Tasks", "Notes"]
    assert out["current"] == "Tasks" and out["fab"] is True and out["quick_add"] is True
    assert out["menu_opens"] is True and out["menu_review_badge"] == "1"
    assert out["after_nav"] == "inbox"
    assert out["desktop_tabbar"] is False and out["desktop_fab"] is False


def _filter_sheet(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 800}).new_page()
        phone.goto(f"{seeded.base_url}/tasks")
        phone.wait_for_selector(".task[data-id]")
        out["button"] = phone.locator("#open-filter").is_visible()
        out["inline_group"] = phone.locator("#group").is_visible()
        out["sheet_closed"] = phone.locator("#sheet").is_visible()
        phone.locator("#open-filter").click()
        phone.locator("#sheet[open]").wait_for()
        out["sections"] = phone.locator("#sheet .sheet-sec h3").all_inner_texts()
        out["heads_before"] = phone.locator(".group-head").all_inner_texts()
        phone.locator("[data-sheet-g=status]").click()
        out["pressed"] = phone.locator("[data-sheet-g=status]").get_attribute("aria-pressed")
        out["heads_after"] = phone.locator(".group-head").all_inner_texts()
        phone.locator("[data-sheet-o=title]").click()
        out["titles"] = phone.locator(
            ".task[data-id] a.title, .task[data-id] .t-title"
        ).all_inner_texts()
        phone.locator("#sheet-done").click()
        phone.locator("#sheet").wait_for(state="hidden")
        out["closed"] = not phone.locator("#sheet").is_visible()
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        desktop.goto(f"{seeded.base_url}/tasks")
        desktop.wait_for_selector(".task[data-id]")
        out["desktop_display"] = desktop.locator("#open-display").is_visible()
        out["desktop_group"] = desktop.locator("#group").is_visible()
        browser.close()
    return out


async def test_phones_filter_and_group_tasks_from_a_bottom_sheet(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _filter_sheet(seeded))
    assert out["button"] is True and out["inline_group"] is False and out["sheet_closed"] is False
    # One connected source: nothing to choose between, so no Source section.
    assert out["sections"] == ["Group by", "Order"]
    assert out["pressed"] == "true" and out["heads_before"] != out["heads_after"]
    assert out["closed"] is True
    # Desktop keeps Group by in the Display menu, closed until asked for.
    assert out["desktop_display"] is True and out["desktop_group"] is False


def _reschedule(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{seeded.base_url}/api/v1/items", data={"title": "Mover", "is_task": True}, headers=hdr
        ).json()["id"]
        today = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
        page.request.patch(
            f"{seeded.base_url}/api/v1/items/{made}", data={"due": today.isoformat()}, headers=hdr
        )
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        chip = page.locator(f'.cal-chip[data-id="{made}"]')
        chip.wait_for()
        out["draggable"] = chip.get_attribute("draggable")
        tomorrow = today + timedelta(days=1)
        cell = page.locator(
            f'.cal-cell[data-day="{tomorrow.year}-{tomorrow.month}-{tomorrow.day}"]'
        )
        chip.drag_to(cell)
        page.locator(".toast.show").wait_for()
        out["toast"] = page.locator(".toast.show").inner_text()
        due = page.request.get(f"{seeded.base_url}/api/v1/items/{made}", headers=hdr).json()[
            "item"
        ]["due_at"]
        out["moved_to"] = str(due)[:10]
        out["expected"] = tomorrow.astimezone(UTC).strftime("%Y-%m-%d")
        out["chip_in_new_cell"] = cell.locator(f'.cal-chip[data-id="{made}"]').count()
        browser.close()
    return out


async def test_upcoming_tasks_can_be_dragged_to_another_day(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _reschedule(seeded))
    assert out["draggable"] == "true"
    assert out["moved_to"] == out["expected"] and out["chip_in_new_cell"] == 1
    assert "Moved to" in str(out["toast"])


def _reschedule_with_keyboard(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{seeded.base_url}/api/v1/items", data={"title": "Keyed", "is_task": True}, headers=hdr
        ).json()["id"]
        today = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
        page.request.patch(
            f"{seeded.base_url}/api/v1/items/{made}", data={"due": today.isoformat()}, headers=hdr
        )
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        chip = page.locator(f'.cal-chip[data-id="{made}"]')
        chip.wait_for()
        chip.focus()
        page.keyboard.press("d")
        later = today + timedelta(days=2)
        # D opens the same picker as the agenda's menu.
        picker = page.get_by_role("dialog", name="Due date")
        picker.get_by_role("textbox", name="Type a date").fill(later.strftime("%Y-%m-%d"))
        expect(picker.locator("#dp-preview")).not_to_be_empty()
        picker.get_by_role("textbox", name="Type a date").press("Enter")
        page.locator(".toast.show").wait_for()
        due = page.request.get(f"{seeded.base_url}/api/v1/items/{made}", headers=hdr).json()[
            "item"
        ]["due_at"]
        out["moved_to"] = str(due)[:10]
        out["expected"] = later.astimezone(UTC).strftime("%Y-%m-%d")
        browser.close()
    return out


async def test_upcoming_d_key_picks_a_new_date_for_the_focused_task(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _reschedule_with_keyboard(seeded))
    assert out["moved_to"] == out["expected"]


def _edit_note_in_place(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Draft", "body": "first"}, headers=hdr
        ).json()["id"]
        page.goto(f"{base}/notes?note={made}")
        page.locator("#note-pane article.doc.editable").focus()
        page.keyboard.press("Enter")
        page.locator("#note-title").fill("")
        page.keyboard.press("Control+s")
        expect(page.locator("#note-err")).not_to_be_empty()
        out["empty_title"] = page.locator("#note-err").inner_text()
        page.locator("#note-title").fill("Final")
        page.locator("#note-body").fill("## Plan\n\nship it")
        page.locator("#note-body").press("Escape")
        page.locator(".note-title", has_text="Final").wait_for()
        out["heading"] = page.locator("#note-pane .body h3").inner_text()
        stored = page.request.get(f"{base}/api/v1/items/{made}", headers=hdr).json()["item"]
        out["stored"] = (stored["title"], stored["body"])
        page.locator("#note-pane article.doc.editable").focus()
        page.keyboard.press("Enter")
        page.locator("#note-body").fill("my unsaved change")
        page.request.patch(
            f"{base}/api/v1/items/{made}", data={"body": "someone else"}, headers=hdr
        )
        page.keyboard.press("Control+s")
        page.get_by_role("button", name="Keep both").wait_for()
        out["conflict"] = True
        page.get_by_role("button", name="Keep theirs").click()
        page.locator("#note-pane .body", has_text="someone else").wait_for()
        out["after_cancel"] = page.locator("#note-pane .body").inner_text().strip()
        browser.close()
    return out


async def test_a_note_can_be_edited_in_place_with_conflict_protection(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _edit_note_in_place(seeded))
    assert out["empty_title"] == "Title cannot be empty."
    assert out["heading"] == "Plan" and out["stored"] == ("Final", "## Plan\n\nship it")
    assert out["conflict"] is True and out["after_cancel"] == "someone else"


def _states(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        page = ctx.new_page()
        made = page.request.post(f"{base}/api/v1/items", data={"title": "Old"}, headers=hdr).json()[
            "id"
        ]
        page.request.patch(f"{base}/api/v1/items/{made}", data={"archived": True}, headers=hdr)
        page.goto(f"{base}/item/{made}")
        page.locator("#archived-note").wait_for()
        out["archived_text"] = page.locator("#archived-note").inner_text()
        page.locator("#archived-note").get_by_role("button", name="Restore").click()
        page.locator("#archived-note").wait_for(state="hidden")
        archived = page.request.get(f"{base}/api/v1/items/{made}", headers=hdr).json()["item"][
            "archived"
        ]
        out["restored"] = archived is False
        page.goto(f"{base}/today")
        out["offline_hidden"] = not page.locator("#offline").is_visible()
        ctx.set_offline(True)
        page.evaluate("window.dispatchEvent(new Event('offline'))")
        page.locator("#offline").wait_for()
        out["offline_text"] = page.locator("#offline").inner_text()
        ctx.set_offline(False)
        page.locator("#offline").wait_for(state="hidden")
        out["back_online"] = True
        page.evaluate("window.dispatchEvent(new Event('offline'))")
        page.locator("#offline").wait_for()
        page.get_by_role("button", name="Retry").click()
        page.locator("#offline").wait_for(state="hidden")
        out["retry_works"] = True
        browser.close()
    return out


async def test_archived_items_and_offline_say_what_happened_and_offer_the_next_step(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _states(seeded))
    assert "Archived." in str(out["archived_text"]) and out["restored"] is True
    assert out["offline_hidden"] is True and "You're offline." in str(out["offline_text"])
    assert out["back_online"] is True and out["retry_works"] is True


def _keymap(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        page.keyboard.press("?")
        page.get_by_role("dialog", name="Keyboard shortcuts").wait_for()
        out["rows"] = page.locator("#keymap-table tbody tr").count()
        out["has_search"] = page.locator("#keymap-table").get_by_text("Search or jump").count()
        out["has_steps"] = (
            page.locator("#keymap-table")
            .get_by_text("Previous / next in the list you came from")
            .count()
        )
        page.keyboard.press("Escape")
        page.get_by_role("dialog", name="Keyboard shortcuts").wait_for(state="hidden")
        page.locator("#filter").focus()
        page.keyboard.type("?")
        out["typing_ignored"] = not page.locator("#keymap").is_visible()
        out["typed"] = page.locator("#filter").input_value()
        page.locator("#filter").blur()
        page.keyboard.press("Control+k")
        page.locator("#palette-input").wait_for()
        page.keyboard.press("?")
        out["palette_wins"] = not page.locator("#keymap").is_visible()
        browser.close()
    return out


async def test_question_mark_lists_shortcuts_but_not_while_typing(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _keymap(seeded))
    assert out["rows"] == 17 and out["has_search"] == 1
    assert out["has_steps"] == 1
    assert out["typing_ignored"] is True and out["typed"] == "?"
    assert out["palette_wins"] is True


def _merge_tags(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title, tag in (("a", "payment"), ("b", "payments"), ("c", "payments")):
            page.request.post(
                f"{base}/api/v1/items", data={"title": title, "tags": [tag]}, headers=hdr
            )
        page.goto(f"{base}/tags")

        def names() -> list[str]:
            tags = page.request.get(f"{base}/api/v1/tags", headers=hdr).json()["items"]
            return sorted(t["name"] for t in tags)

        page.get_by_role("button", name="Merge #payment into #payments").click()
        toast = page.locator(".toast.show", has_text="Merged #payment into #payments")
        expect(toast).to_be_visible()
        out["after_merge"] = names()
        toast.get_by_role("button", name="Undo").click()
        expect(page.get_by_role("button", name="Merge #payment into #payments")).to_be_visible()
        out["after_undo"] = names()
        # Renaming onto a name another tag has merges into it, and the toast says so.
        page.get_by_role("button", name=re.compile(r"^Actions for #payment,")).click()
        page.get_by_role("menuitem", name="Rename").click()
        page.get_by_label("New tag name").fill("payments")
        page.get_by_role("button", name="Save").click()
        merged = page.locator(".toast.show", has_text="Merged #payment into #payments")
        expect(merged).to_be_visible()
        out["after_rename"] = names()
        browser.close()
    return out


async def test_merging_similar_tags_names_both_and_can_be_undone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _merge_tags(seeded))
    assert out["after_merge"] == ["payments"]
    assert out["after_undo"] == ["payment", "payments"]
    assert out["after_rename"] == ["payments"]


def _snooze(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        ids = [
            page.request.post(
                f"{base}/api/v1/items", data={"title": f"Snooze {n}", "is_task": True}, headers=hdr
            ).json()["id"]
            for n in range(3)
        ]
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        pick(page.locator(f'.task[data-id="{ids[0]}"]'))
        page.locator("[data-bulk=snooze]").click()
        menu = page.get_by_role("menu", name="Snooze until")
        menu.wait_for()
        out["choices"] = [
            t.split("\n")[0] for t in menu.locator("button.menu-item").all_inner_texts()
        ]
        page.keyboard.press("Escape")
        menu.wait_for(state="hidden")
        out["untouched"] = page.request.get(f"{base}/api/v1/items/{ids[0]}", headers=hdr).json()[
            "item"
        ]["snoozed_until"]
        page.locator("[data-bulk=snooze]").click()
        menu.wait_for()
        menu.get_by_role("menuitem", name="Tomorrow").click()
        page.locator(".toast.show", has_text="Snoozed until").wait_for()
        out["toast"] = page.locator(".toast.show").inner_text()
        snoozed = page.request.get(f"{base}/api/v1/items/{ids[0]}", headers=hdr).json()["item"][
            "snoozed_until"
        ]
        tomorrow = (datetime.now(UTC) + timedelta(days=1)).replace(hour=8, minute=30)
        out["stored"] = str(snoozed)[:16]
        out["expected"] = tomorrow.strftime("%Y-%m-%dT%H:%M")
        page.goto(f"{base}/item/{ids[1]}")
        page.get_by_role("button", name="Snooze", exact=True).click()
        menu.wait_for()
        later = datetime.now(UTC) + timedelta(days=5)
        # Any other day is the shared date picker, here with typed text.
        menu.get_by_role("menuitem", name="Pick a date…").click()
        picker = page.get_by_role("dialog", name="Snooze until")
        picker.get_by_role("textbox", name="Type a date").fill(later.strftime("%Y-%m-%d"))
        sync_api.expect(picker.locator("#dp-preview")).not_to_be_empty()
        picker.get_by_role("textbox", name="Type a date").press("Enter")
        page.locator(".toast.show", has_text="Snoozed until").wait_for()
        picked = page.request.get(f"{base}/api/v1/items/{ids[1]}", headers=hdr).json()["item"][
            "snoozed_until"
        ]
        out["picked"] = str(picked)[:10]
        out["picked_expected"] = later.strftime("%Y-%m-%d")
        browser.close()
    return out


async def test_snooze_menu_offers_when_and_applies_the_choice(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _snooze(seeded))
    # The set times, then any other day in the shared date picker.
    assert out["choices"][-3:] == ["Tomorrow", "Next week", "Pick a date…"]  # type: ignore[index]
    assert out["untouched"] is None
    assert out["stored"] == out["expected"] and "until" in str(out["toast"])
    assert out["picked"] == out["picked_expected"]


def _search_help(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title in ("Wallets", "Wallets spec"):
            page.request.post(f"{base}/api/v1/items", data={"title": title}, headers=hdr)
        page.goto(f"{base}/search?q=walets")
        page.get_by_text("Did you mean").wait_for()
        out["empty"] = page.locator("#list .empty").inner_text()
        page.get_by_role("link", name="wallets").click()
        page.locator("[data-search-in]").first.wait_for()
        out["after_click"] = page.locator("#q").input_value()
        page.fill("#q", "is:overdu")
        page.keyboard.press("Enter")
        page.locator("#q-hint", has_text="did you mean").wait_for()
        out["invalid"] = page.locator("#q").get_attribute("aria-invalid")
        out["hint"] = page.locator("#q-hint").inner_text()
        page.fill("#q", "wallets")
        page.keyboard.press("Enter")
        page.locator("[data-search-in]").first.wait_for()
        out["cleared"] = page.locator("#q").get_attribute("aria-invalid")
        browser.close()
    return out


async def test_search_suggests_a_spelling_and_explains_a_bad_query(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _search_help(seeded))
    assert "No matches for" in str(out["empty"]) and "walets" in str(out["empty"])
    assert out["after_click"] == "wallets"
    assert out["invalid"] == "true" and "overdue" in str(out["hint"])
    assert out["cleared"] is None


def _hidden_search(seeded: Seeded) -> str:
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = [
            page.request.post(
                f"{base}/api/v1/items", data={"title": f"Osprey {n}"}, headers=hdr
            ).json()["id"]
            for n in range(3)
        ]
        page.request.post(
            f"{base}/api/v1/items/bulk", data={"action": "archive", "ids": made[:1]}, headers=hdr
        )
        page.request.post(
            f"{base}/api/v1/items/bulk",
            data={"action": "snooze", "ids": made[1:], "until": "tomorrow 9am"},
            headers=hdr,
        )
        page.goto(f"{base}/search?q=osprey")
        page.get_by_text("matches are hidden").wait_for()
        text = page.locator("#list .empty").inner_text()
        browser.close()
    return text


async def test_an_empty_search_says_matches_are_hidden_and_why(seeded: Seeded) -> None:
    text = await asyncio.to_thread(_in_browser_thread, lambda: _hidden_search(seeded))
    assert "3 matches are hidden: they are archived, in an archived project, or snoozed." in text


def _sync_banner(seeded: Seeded, state: str) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Book dentist"}, headers=hdr
        ).json()["id"]

        def as_synced(route: Any) -> None:
            body = route.fetch().json()
            body["source"] = "todoist"
            route.fulfill(json=body)

        def counts(route: Any) -> None:
            body = route.fetch().json()
            body["sources"] = [
                {"name": "todoist", "state": state, "last_sync_age_secs": 172800, "is_remote": True}
            ]
            route.fulfill(json=body)

        page.route(f"**/api/ui/items/{made}/view", as_synced)
        page.route("**/api/ui/nav/counts", counts)
        page.goto(f"{base}/item/{made}")
        if state == "ok":
            page.locator("#title").wait_for()
            page.wait_for_timeout(600)
            out["visible"] = page.locator("#sync-note").is_visible()
        else:
            page.locator("#sync-note").wait_for()
            out["text"] = page.locator("#sync-note").inner_text()
            out["link"] = page.get_by_role("link", name="Reconnect Todoist").get_attribute("href")
        local = page.request.post(
            f"{base}/api/v1/items", data={"title": "Mine"}, headers=hdr
        ).json()["id"]
        page.unroute(f"**/api/ui/items/{made}/view")
        page.goto(f"{base}/item/{local}")
        page.wait_for_timeout(600)
        out["local_visible"] = page.locator("#sync-note").is_visible()
        browser.close()
    return out


async def test_a_synced_item_says_when_its_source_is_failing(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sync_banner(seeded, "failing"))
    assert "Todoist sync is failing." in str(out["text"])
    assert "last synced" in str(out["text"]) and "made at Todoist" in str(out["text"])
    assert out["link"] == "/settings/connect" and out["local_visible"] is False


async def test_a_healthy_source_shows_no_banner(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _sync_banner(seeded, "ok"))
    assert out["visible"] is False and out["local_visible"] is False


def _resolve_conflict(seeded: Seeded, choice: str) -> dict[str, object]:
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Spec", "body": "original"}, headers=hdr
        ).json()["id"]
        page.goto(f"{base}/notes?note={made}")
        page.locator("#note-pane article.doc.editable").focus()
        page.keyboard.press("Enter")
        page.locator("#note-body").fill("MINE")
        page.request.patch(f"{base}/api/v1/items/{made}", data={"body": "THEIRS"}, headers=hdr)
        page.keyboard.press("Control+s")
        page.get_by_role("button", name="Keep both").wait_for()
        out["panels"] = page.locator(".conf-text").all_inner_texts()
        page.get_by_role("button", name=choice).click()
        page.locator("#note-pane .note-bar").wait_for()
        page.wait_for_timeout(500)
        out["stored"] = page.request.get(f"{base}/api/v1/items/{made}", headers=hdr).json()["item"][
            "body"
        ]
        browser.close()
    return out


async def test_a_conflict_shows_both_versions_and_keep_both_joins_them(seeded: Seeded) -> None:
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _resolve_conflict(seeded, "Keep both")
    )
    assert out["panels"] == ["MINE", "THEIRS"]
    assert out["stored"] == "THEIRS\n\n---\n\nMINE"


async def test_keep_mine_overwrites_with_the_unsaved_text(seeded: Seeded) -> None:
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _resolve_conflict(seeded, "Keep mine")
    )
    assert out["stored"] == "MINE"


async def test_keep_theirs_leaves_the_other_version_untouched(seeded: Seeded) -> None:
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _resolve_conflict(seeded, "Keep theirs")
    )
    assert out["stored"] == "THEIRS"


def _link_picker(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(
            f"{base}/api/v1/items", data={"title": "Wallets", "is_task": True}, headers=hdr
        )
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Kickoff", "body": ""}, headers=hdr
        ).json()["id"]
        page.goto(f"{base}/notes?note={made}")
        page.locator("#note-pane article.doc.editable").focus()
        page.keyboard.press("Enter")
        area = page.locator("#note-body")
        area.press_sequentially("See [[Wall")
        menu = page.get_by_role("listbox", name="Link to an item or note")
        menu.wait_for()
        out["options"] = [t.split("\n")[0] for t in menu.locator("button").all_inner_texts()]
        page.keyboard.press("Enter")
        out["inserted"] = area.input_value()
        menu.wait_for(state="detached")
        area.press_sequentially(" and [[Wallet copy deck")
        menu.wait_for()
        out["create_option"] = menu.locator("button").last.inner_text().split("\n")[0]
        page.keyboard.press("Escape")
        menu.wait_for(state="detached")
        out["after_escape"] = area.input_value()
        area.press_sequentially(" plain words")
        out["no_menu_for_plain"] = page.get_by_role("listbox").count() == 0
        area.press_sequentially(" and [[Wallet copy deck")
        menu.wait_for()
        menu.locator("button").last.click()
        page.locator(".toast.show", has_text="Added to Notes").wait_for()
        out["with_created"] = area.input_value()
        titles = [
            i["title"]
            for i in page.request.get(
                f"{base}/api/v1/queries/find-items?is_task=false&limit=50", headers=hdr
            ).json()["items"]
        ]
        out["created_exists"] = "Wallet copy deck" in titles
        browser.close()
    return out


async def test_typing_double_brackets_suggests_items_and_offers_to_create_a_note(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _link_picker(seeded))
    assert out["options"][0] == "Wallets"  # type: ignore[index]
    assert out["inserted"] == "See [[Wallets]]"
    assert str(out["create_option"]).startswith("Create note")
    assert out["after_escape"] == "See [[Wallets]] and [[Wallet copy deck"
    assert out["no_menu_for_plain"] is True
    assert str(out["with_created"]).endswith("[[Wallet copy deck]]")
    assert out["created_exists"] is True


def _pin_notes(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        ids = {
            t: page.request.post(f"{base}/api/v1/items", data={"title": t}, headers=hdr).json()[
                "id"
            ]
            for t in ("Older note", "Newest note")
        }
        page.goto(f"{base}/notes?note={ids['Older note']}")
        page.get_by_role("button", name="Pin", exact=True).click()
        page.get_by_role("button", name="Unpin", exact=True).wait_for()
        out["heads"] = page.locator("#note-list .group-head").all_inner_texts()
        out["first_row"] = page.locator(".note-row b").first.inner_text()
        page.reload()
        page.locator(".note-row").first.wait_for()
        out["after_reload"] = page.locator("#note-list .group-head").first.inner_text()
        out["first_after_reload"] = page.locator(".note-row b").first.inner_text()
        page.get_by_role("button", name="Unpin", exact=True).click()
        page.get_by_role("button", name="Pin", exact=True).wait_for()
        out["heads_after_unpin"] = page.locator("#note-list .group-head").all_inner_texts()
        browser.close()
    return out


async def test_pinned_notes_sit_at_the_top_and_stay_pinned(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _pin_notes(seeded))
    assert out["heads"][0] == "Pinned" and out["first_row"] == "Older note"  # type: ignore[index]
    assert out["after_reload"] == "Pinned" and out["first_after_reload"] == "Older note"
    assert "Pinned" not in out["heads_after_unpin"]  # type: ignore[operator]


def _pin_order(seeded: Seeded) -> list[str]:
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        ids = {
            t: page.request.post(f"{base}/api/v1/items", data={"title": t}, headers=hdr).json()[
                "id"
            ]
            for t in ("Pinned earlier", "Pinned later")
        }
        for title in ("Pinned later", "Pinned earlier"):
            page.request.patch(
                f"{base}/api/v1/items/{ids[title]}", data={"pinned": True}, headers=hdr
            )
            page.wait_for_timeout(30)
        page.goto(f"{base}/notes")
        page.locator(".note-row").first.wait_for()
        rows = page.locator(".note-row b").all_inner_texts()
        browser.close()
    return rows


async def test_the_most_recent_pin_is_first_in_the_pinned_group(seeded: Seeded) -> None:
    rows = await asyncio.to_thread(_in_browser_thread, lambda: _pin_order(seeded))
    assert rows[:2] == ["Pinned earlier", "Pinned later"], rows


def _hover_card(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        target = page.request.post(
            f"{base}/api/v1/items",
            data={"title": "Feature flag rollout", "is_task": True},
            headers=hdr,
        ).json()["id"]
        due = (datetime.now(UTC) + timedelta(days=3)).isoformat()
        page.request.patch(f"{base}/api/v1/items/{target}", data={"due": due}, headers=hdr)
        note = page.request.post(
            f"{base}/api/v1/items",
            data={
                "title": "Plan",
                "body": "Ship behind [[Feature flag rollout]] and [[Missing note]].",
            },
            headers=hdr,
        ).json()["id"]
        page.goto(f"{base}/notes?note={note}")
        link = page.locator("#note-pane .body a", has_text="Feature flag rollout")
        link.wait_for()
        link.hover()
        page.wait_for_timeout(150)
        out["too_early"] = page.locator("#hover-card").count()
        card = page.locator("#hover-card")
        card.wait_for()
        out["card"] = card.inner_text()
        out["meta"] = card.locator(".meta").first.inner_text()
        page.mouse.move(5, 5)
        card.wait_for(state="detached")
        out["gone"] = True
        page.locator("#note-pane .body .unresolved", has_text="Missing note").hover()
        page.wait_for_timeout(700)
        out["unresolved_card"] = page.locator("#hover-card").count()
        link.focus()
        page.keyboard.press("Space")
        card.wait_for()
        out["via_keyboard"] = True
        page.keyboard.press("Escape")
        card.wait_for(state="detached")
        browser.close()
    return out


async def test_hovering_a_linked_item_previews_it_after_a_short_delay(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _hover_card(seeded))
    assert out["too_early"] == 0
    assert "Feature flag rollout" in str(out["card"]) and "Due" in str(out["card"])
    # One source and no project: the line is the id alone, with no separator left hanging.
    assert re.fullmatch(r"#\d+", str(out["meta"]).strip()), out["meta"]
    assert out["gone"] is True and out["unresolved_card"] == 0 and out["via_keyboard"] is True


def _row_menu(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        page = ctx.new_page()
        ids = {
            n: page.request.post(
                f"{base}/api/v1/items", data={"title": n, "is_task": True}, headers=hdr
            ).json()["id"]
            for n in ("Alpha", "Beta", "Gamma")
        }
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        row = page.locator(f'.task[data-id="{ids["Alpha"]}"]')
        row.click(button="right")
        menu = page.get_by_role("menu", name="Task actions")
        menu.wait_for()
        out["items"] = [t.split("\n")[0] for t in menu.locator("button").all_inner_texts()]
        page.keyboard.press("Escape")
        menu.wait_for(state="detached")
        out["still_open"] = page.request.get(
            f"{base}/api/v1/items/{ids['Alpha']}", headers=hdr
        ).json()["item"]["done"]
        page.locator("h1").click(button="right")
        out["no_menu_off_row"] = page.get_by_role("menu").count()
        row.click(button="right")
        menu.get_by_role("menuitem", name="Copy link").click()
        page.locator(".toast.show", has_text="Link copied").wait_for()
        out["clipboard"] = page.evaluate("navigator.clipboard.readText()")
        page.locator(f'.task[data-id="{ids["Beta"]}"]').click(button="right")
        menu.get_by_role("menuitem", name="Complete").click()
        page.locator(".toast.show", has_text="Completed").wait_for()
        out["done"] = page.request.get(f"{base}/api/v1/items/{ids['Beta']}", headers=hdr).json()[
            "item"
        ]["done"]
        page.locator(f'.task[data-id="{ids["Gamma"]}"]').click(button="right")
        menu.get_by_role("menuitem", name="Snooze").click()
        page.get_by_role("menu", name="Snooze until").wait_for()
        out["snooze_menu"] = True
        browser.close()
    return out


async def test_right_clicking_a_task_offers_its_actions(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _row_menu(seeded))
    assert out["items"] == [
        "Open",
        "Complete",
        "Tomorrow",
        "Pick a date…",
        "Snooze…",
        "Select",
        "Copy link",
        "Archive",
    ]
    assert out["still_open"] is False and out["no_menu_off_row"] == 0
    assert "/item/" in str(out["clipboard"]) and out["done"] is True
    assert out["snooze_menu"] is True


def _date_picker(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Dated", "is_task": True}, headers=hdr
        ).json()["id"]

        def due() -> str | None:
            item = page.request.get(f"{base}/api/v1/items/{made}", headers=hdr).json()["item"]
            return None if item["due_at"] is None else str(item["due_at"])[:10]

        page.goto(f"{base}/item/{made}")
        show_property(page, "Due date")
        dialog = page.get_by_role("dialog", name="Due date")
        dialog.wait_for()
        dialog.get_by_label("Type a date").fill("zzzzzz qqq")
        dialog.locator("#dp-preview", has_text="not a date I can read").wait_for()
        page.keyboard.press("Enter")
        out["unreadable_saved"] = due()
        dialog.get_by_label("Type a date").fill("2031-03-14")
        dialog.locator("#dp-preview", has_text="in").wait_for()
        out["preview"] = dialog.locator("#dp-preview").inner_text()
        page.keyboard.press("Enter")
        page.locator("#due-btn", has_text="Mar").wait_for()
        out["typed"] = due()
        page.locator("#due-btn").click()
        dialog.wait_for()
        out["month"] = dialog.locator(".dp-head b").inner_text()
        dialog.get_by_label("Next month").click()
        out["next_month"] = dialog.locator(".dp-head b").inner_text()
        dialog.get_by_role("button", name="20 April").click()
        page.locator("#due-btn", has_text="Apr").wait_for()
        out["picked"] = due()
        page.locator("#due-btn").click()
        dialog.wait_for()
        page.keyboard.press("Escape")
        dialog.wait_for(state="detached")
        out["after_escape"] = due()
        page.locator("#due-btn").click()
        dialog.get_by_role("button", name="No date").click()
        page.locator("#due-btn", has_text="Set date").wait_for()
        out["cleared"] = due()
        browser.close()
    return out


async def test_the_date_picker_reads_plain_dates_and_offers_a_calendar(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _date_picker(seeded))
    assert out["unreadable_saved"] is None
    assert "in" in str(out["preview"])
    assert out["typed"] == "2031-03-14"
    assert out["month"] == "March 2031" and out["next_month"] == "April 2031"
    assert out["picked"] == "2031-04-20" and out["after_escape"] == "2031-04-20"
    assert out["cleared"] is None


def _no_access(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        page = ctx.new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Compliance 2026"}, headers=hdr
        ).json()["id"]

        def as_placeholder(route: Any) -> None:
            body = route.fetch().json()
            body.update(
                placeholder=True,
                status="placeholder",
                source="azure",
                external_id="900",
                external_url="https://dev.azure.com/acme/_workitems/edit/900",
                can=item_can("azure"),
            )
            route.fulfill(json=body)

        page.route(f"**/api/ui/items/{made}/view", as_placeholder)
        page.goto(f"{base}/item/{made}")
        panel = page.locator("#no-access")
        panel.wait_for()
        out["text"] = panel.inner_text()
        out["open_link"] = page.get_by_role(
            "link", name="Open in Azure DevOps"
        ).first.get_attribute("href")
        out["edit_hidden"] = not page.locator("#body-view.editable").is_visible()
        page.get_by_role("button", name="Copy access request").click()
        page.locator(".toast.show", has_text="Access request copied").wait_for()
        out["clipboard"] = page.evaluate("navigator.clipboard.readText()")
        page.unroute(f"**/api/ui/items/{made}/view")
        page.goto(f"{base}/item/{made}")
        page.locator("#title").wait_for()
        page.wait_for_timeout(400)
        out["normal_panel"] = page.locator("#no-access").is_visible()
        out["normal_edit"] = page.locator("#body-view.editable").is_visible()
        browser.close()
    return out


async def test_an_unsynced_item_explains_why_and_offers_the_way_in(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _no_access(seeded))
    text = str(out["text"])
    assert "Compliance 2026" in text and "not synced" in text and "do not have access" in text
    assert out["open_link"] == "https://dev.azure.com/acme/_workitems/edit/900"
    assert out["edit_hidden"] is True
    assert "Compliance 2026" in str(out["clipboard"]) and "Azure DevOps" in str(out["clipboard"])
    assert out["normal_panel"] is False and out["normal_edit"] is True


def _show_done(seeded: Seeded) -> dict[str, object]:
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Wrapped up", "is_task": True}, headers=hdr
        ).json()["id"]
        page.request.patch(f"{base}/api/v1/items/{made}", data={"done": True}, headers=hdr)
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["hidden"] = page.locator(".task", has_text="Wrapped up").count()
        open_filter(page).get_by_label("Show done").check()
        page.locator(".task", has_text="Wrapped up").wait_for()
        out["shown"] = True
        open_filter(page).get_by_label("Show done").uncheck()
        page.locator(".task", has_text="Wrapped up").wait_for(state="detached")
        out["hidden_again"] = True
        browser.close()
    return out


async def test_show_done_reveals_finished_tasks_and_hides_them_again(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _show_done(seeded))
    assert out == {"hidden": 0, "shown": True, "hidden_again": True}


def _assigned_filter(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        hdr = {"X-Requested-With": "NotesMCP"}
        # Local tasks count as mine once my name is set and a task carries it.
        page.request.put(f"{base}/api/v1/settings/me", data={"name": "Sam Lee"}, headers=hdr)
        tasks = page.request.get(f"{base}/api/ui/tasks/view", headers=hdr).json()["items"]
        page.request.patch(
            f"{base}/api/v1/items/{tasks[0]['id']}",
            data={"assignee": "sam lee"},
            headers=hdr,
        )
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        out["all"] = page.locator(".task[data-id]").count()
        menu = open_filter(page)
        expect(menu.get_by_label("Assigned to me")).to_be_enabled()
        rows = page.locator(".task[data-id]")
        # The server answers "assigned to me" (assignee=me), so the rows change once it has.
        menu.get_by_label("Assigned to me").check()
        expect(rows).not_to_have_count(int(out["all"]))
        out["mine"] = rows.count()
        open_filter(page).get_by_label("Assigned to me").uncheck()
        expect(rows).to_have_count(int(out["all"]))
        out["back"] = rows.count()
        browser.close()
    return out


async def test_assigned_to_me_narrows_the_task_list(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _assigned_filter(seeded))
    assert int(out["all"]) > int(out["mine"]) >= 1  # type: ignore[call-overload]
    assert out["back"] == out["all"]


def _today_pinned(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/today")
        page.locator("#act").wait_for()
        page.wait_for_function(
            "() => !document.getElementById('getstarted').hidden"
            " || !!document.querySelector('#act .row, #act .empty')"
        )
        out["empty_hidden"] = page.locator("#pin-sec").is_hidden()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Kickoff notes"}, headers=hdr
        ).json()["id"]
        page.request.patch(f"{base}/api/v1/items/{made}", data={"pinned": True}, headers=hdr)
        page.reload()
        link = page.locator("#pin a", has_text="Kickoff notes")
        link.wait_for()
        out["href"] = link.get_attribute("href")
        out["id"] = made
        browser.close()
    return out


async def test_today_shows_pinned_notes_and_hides_the_section_when_empty(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today_pinned(seeded))
    assert out["empty_hidden"] is True
    assert out["href"] == f"/notes?note={out['id']}"


def _insights_pivot(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        past = (datetime.now(UTC) - timedelta(days=3)).isoformat()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Late one", "is_task": True}, headers=hdr
        ).json()["id"]
        page.request.patch(f"{base}/api/v1/items/{made}", data={"due": past}, headers=hdr)
        open_tasks = len(page.request.get(f"{base}/api/ui/tasks/view", headers=hdr).json()["items"])
        page.goto(f"{base}/insights")
        page.locator("#pivot tfoot").wait_for()
        out["open_tasks"] = open_tasks
        out["total"] = int(page.locator("#pivot tfoot td").last.inner_text())
        out["overdue_total"] = int(page.locator("#pivot tfoot td").nth(1).inner_text())
        page.get_by_label("Rows").select_option("source")
        page.locator("#pivot th", has_text="Source").wait_for()
        out["source_rows"] = page.locator("#pivot tbody tr").count()
        with page.expect_download() as dl:
            page.get_by_role("button", name="Export CSV").click()
        out["csv_name"] = dl.value.suggested_filename
        csv_text = Path(str(dl.value.path())).read_text(encoding="utf-8")
        out["csv_head"] = csv_text.splitlines()[0]
        out["csv_rows"] = len(csv_text.splitlines())
        out["workload"] = page.locator("#load").inner_text()
        page.get_by_role("button", name="Quarter").click()
        out["quarter_pressed"] = page.get_by_role("button", name="Quarter").get_attribute(
            "aria-pressed"
        )
        browser.close()
    return out


async def test_insights_open_work_pivot_totals_match_the_task_list(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _insights_pivot(seeded))
    assert out["total"] == out["open_tasks"] and int(out["overdue_total"]) >= 1  # type: ignore[call-overload]
    assert int(out["source_rows"]) >= 1  # type: ignore[call-overload]
    assert out["csv_name"] == "open-work-by-source.csv"
    assert out["csv_head"] == "Source,Overdue,Waiting,Ready,Total"
    assert int(out["csv_rows"]) == int(out["source_rows"]) + 1  # type: ignore[call-overload]
    assert out["quarter_pressed"] == "true"


def _project_page(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        proj = page.request.post(
            f"{base}/api/v1/projects",
            data={"name": "Revamp"},
            headers=hdr,
        ).json()["id"]
        ids = {
            t: page.request.post(
                f"{base}/api/v1/items",
                data={"title": t, "is_task": True, "project_id": proj},
                headers=hdr,
            ).json()["id"]
            for t in ("Contract", "Rollout")
        }
        page.request.post(
            f"{base}/api/v1/links",
            data={
                "from_item_id": ids["Contract"],
                "to_item_id": ids["Rollout"],
                "link_type": "blocks",
            },
            headers=hdr,
        )
        page.goto(f"{base}/projects")
        page.locator("#list").get_by_role("link", name="Revamp").click()
        page.locator("#title", has_text="Revamp").wait_for()
        out["url"] = page.url.endswith(f"/projects/{proj}")
        page.locator("#blocking a", has_text="Contract").wait_for()
        out["tiles"] = page.locator("#sub").inner_text()
        out["tasks"] = page.locator("#tasks .row").count()
        page.goto(f"{base}/projects/01NOSUCHPROJECT0000000000")
        # An unknown project is one empty state, without the project's controls (R4W-B3).
        missing = page.locator("#project-missing .empty")
        missing.wait_for(state="visible")
        out["error"] = missing.inner_text()
        browser.close()
    return out


async def test_a_project_page_opens_from_the_list_and_shows_its_work(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _project_page(seeded))
    assert out["url"] is True and out["tasks"] == 2
    assert "of 2 done" in str(out["tiles"])  # C27: the figures are one line under the title
    assert "does not exist" in str(out["error"])


def _projects_grouping(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        proj = page.request.post(
            f"{base}/api/v1/projects",
            data={"name": "Grouped"},
            headers=hdr,
        ).json()["id"]
        page.request.post(
            f"{base}/api/v1/items",
            data={"title": "T", "is_task": True, "project_id": proj},
            headers=hdr,
        )
        page.goto(f"{base}/projects")
        page.locator("tbody tr").first.wait_for()
        out["intro"] = page.get_by_text("A project is a folder of local notes").count()
        out["tag"] = page.locator("tbody tr", has_text="Grouped").locator(".src-tag").count()
        out["group_rows"] = page.locator("tr.group-row").count()
        out["grouping_shown"] = page.locator("#proj-group").is_visible()
        browser.close()
    return out


async def test_projects_page_with_one_source_has_no_source_chip_or_grouping(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _projects_grouping(seeded))
    # One connected source: no chip and no grouping by source; no paragraph defines "project".
    assert out["intro"] == 0 and out["tag"] == 0
    assert out["group_rows"] == 0 and out["grouping_shown"] is False


def _tags_layout(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title, tag in (
            ("a", "invoices"),
            ("b", "invoices"),
            ("c", "invoice"),
            ("d", "unrelated"),
        ):
            page.request.post(
                f"{base}/api/v1/items", data={"title": title, "tags": [tag]}, headers=hdr
            )
        page.goto(f"{base}/tags")
        page.locator("tbody tr").first.wait_for()
        out["chips"] = page.locator("tbody tr .pill", has_text="Looks like").all_inner_texts()
        out["chip_rows"] = [
            r.inner_text().split("\n")[0]
            for r in page.locator("tbody tr")
            .filter(has=page.locator(".pill", has_text="Looks like"))
            .all()
        ]
        out["panels"] = page.locator("#list .panel").count()
        browser.close()
    return out


async def test_tags_page_marks_look_alike_tags_and_uses_separate_cards(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tags_layout(seeded))
    assert out["chips"] == ["Looks like #invoices"] and out["chip_rows"] == ["#invoice"]
    assert out["panels"] == 2


def _tree_kinds(seeded: Seeded) -> dict[str, str]:
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(
            f"{base}/api/v1/items", data={"title": "Kind task", "is_task": True}, headers=hdr
        )
        page.request.post(
            f"{base}/api/v1/items", data={"title": "Kind note", "is_task": False}, headers=hdr
        )
        page.goto(f"{base}/tree")
        out = {}
        for title in ("Kind task", "Kind note"):
            row = page.locator("tbody tr", has_text=title)
            row.wait_for()
            cell = row.locator("td").first
            out[title] = cell.locator("svg.st").first.get_attribute("aria-label") or ""
            out[title + " words"] = cell.inner_text().strip()
        browser.close()
    return out


async def test_tree_rows_mark_tasks_and_notes_by_icon_alone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tree_kinds(seeded))
    # The icon names the kind for a screen reader; the row no longer repeats it in words.
    assert out["Kind task"] == "Open" and out["Kind note"] == "Note"
    # The words are the title and the item's id, never "Task" or "Note".
    assert re.fullmatch(r"Kind task\s+#\d+", out["Kind task words"]), out
    assert re.fullmatch(r"Kind note\s+#\d+", out["Kind note words"]), out


def _map_controls(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        pa = page.request.post(
            f"{base}/api/v1/projects",
            data={"name": "Alpha"},
            headers=hdr,
        ).json()["id"]
        pb = page.request.post(
            f"{base}/api/v1/projects", data={"name": "Beta"}, headers=hdr
        ).json()["id"]

        def make(title: str, proj: str) -> str:
            return str(
                page.request.post(
                    f"{base}/api/v1/items",
                    data={"title": title, "is_task": True, "project_id": proj},
                    headers=hdr,
                ).json()["id"]
            )

        a1, a2, b1, b2 = (
            make("Alpha one", pa),
            make("Alpha two", pa),
            make("Beta one", pb),
            make("Beta two", pb),
        )
        for blocker, blocked in ((a1, a2), (b1, b2)):
            page.request.post(
                f"{base}/api/v1/links",
                data={"from_item_id": blocker, "to_item_id": blocked, "link_type": "blocks"},
                headers=hdr,
            )
        page.goto(f"{base}/map")
        page.locator("svg[aria-label='Dependency map']").wait_for()
        page.locator("#main").get_by_label("Project", exact=True).select_option(label="Alpha")
        page.wait_for_timeout(200)
        svg = page.locator("svg[aria-label='Dependency map']").text_content() or ""
        out["alpha_only"] = "Alpha one" in svg and "Beta one" not in svg
        page.locator("#main").get_by_label("Project", exact=True).select_option(value="")
        page.get_by_role("button", name="List").click()
        page.locator("#view table.grid").wait_for()
        rows = page.locator("#view table.grid tbody tr").all_inner_texts()
        out["list_rows"] = len(rows)
        out["list_text"] = " ".join(rows)
        page.get_by_role("button", name="Graph").click()
        page.locator("svg[aria-label='Dependency map']").wait_for()
        browser.close()
    return out


async def test_map_can_filter_by_project_and_switch_to_a_list(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _map_controls(seeded))
    assert out["alpha_only"] is True and out["list_rows"] >= 2
    assert "Alpha two" in str(out["list_text"]) and "Alpha one" in str(out["list_text"])


def _agent_thread_ui(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    now = datetime.now(UTC).isoformat()
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/agents")
        page.get_by_text("Agent coordination (advanced)").click()
        page.get_by_label("Message every agent").wait_for()
        # Not the group chat mode's name: this thread has no approval.
        expect(page.get_by_role("heading", name="Broadcast to all agents")).to_be_visible()
        out["empty_hint"] = page.locator("#thread").inner_text()
        page.get_by_role("button", name="Send").click()
        out["blank"] = page.locator("#thread-err").inner_text()
        page.get_by_label("Message every agent").fill("hello agents")
        page.get_by_role("button", name="Send").click()
        page.locator("#thread-err", has_text="No agent has registered").wait_for()
        out["kept_text"] = page.get_by_label("Message every agent").input_value()

        msgs = [
            {
                "id": "02",
                "from_prefix": "nmk_b",
                "to_prefix": "nmk_a",
                "reply_to": None,
                "body": "Yes, I will tell you when finance signs off.",
                "created_at": now,
                "acked_at": None,
            },
            {
                "id": "01",
                "from_prefix": "nmk_a",
                "to_prefix": "nmk_b",
                "reply_to": None,
                "body": "Can you watch Payments API contract?",
                "created_at": now,
                "acked_at": None,
            },
        ]
        page.route(
            "**/api/v1/messages*",
            lambda route: route.fulfill(
                json={"items": msgs, "next_cursor": "01", "limit": 30, "total": None}
            ),
        )
        page.reload()
        page.get_by_text("Agent coordination (advanced)").click()
        page.locator("#thread .row").first.wait_for()
        out["order"] = [t.split("\n")[0] for t in page.locator("#thread .row").all_inner_texts()]
        out["bodies"] = page.locator("#thread").inner_text()
        browser.close()
    return out


async def test_agents_page_shows_the_thread_and_reports_when_nobody_can_receive(
    seeded: Seeded,
) -> None:
    from notesmcp.security import api_keys as ak

    # With no key the page is one empty state; the thread is for tools that hold a key.
    await ak.mint(seeded.svc.cache, label="Claude laptop", scope="write", kind="agent")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _agent_thread_ui(seeded))
    assert "No messages yet" in str(out["empty_hint"])
    assert "Type a message first" in str(out["blank"]) and out["kept_text"] == "hello agents"
    assert len(out["order"]) == 2  # type: ignore[arg-type]
    assert str(out["bodies"]).index("watch Payments") < str(out["bodies"]).index(
        "finance signs off"
    )


def _todays_note(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        page.goto(f"{base}/notes")
        page.locator("#note-list").wait_for()
        page.get_by_role("button", name="Today's note").click()
        page.locator("#note-pane .note-title", has_text=today).wait_for()
        out["opened"] = True
        page.get_by_role("button", name="Today's note").click()
        page.wait_for_timeout(500)
        titles = page.request.get(
            f"{base}/api/v1/queries/find-items?is_task=false&limit=100",
            data={},
            headers={"X-Requested-With": "NotesMCP"},
        ).json()["items"]
        out["count"] = sum(1 for i in titles if i["title"] == today)
        browser.close()
    return out


async def test_todays_note_is_created_once_and_reopened(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _todays_note(seeded))
    assert out["opened"] is True
    assert out["count"] == 1


def _project_updates_ui(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        proj = page.request.post(
            f"{base}/api/v1/projects",
            data={"name": "Targeted"},
            headers=hdr,
        ).json()["id"]
        page.goto(f"{base}/projects/{proj}")
        page.locator("#title", has_text="Targeted").wait_for()
        page.get_by_role("tab", name="Overview").click()
        out["no_updates"] = page.locator("#updates-section").is_visible()
        out["burn"] = page.locator("#burn svg").get_attribute("aria-label")
        page.get_by_role("button", name="Post update").first.click()
        dialog = page.get_by_role("dialog", name="Post an update")
        dialog.wait_for()
        dialog.get_by_role("button", name="Post update").click()
        out["blank_error"] = dialog.locator("#ud-err").inner_text()
        dialog.get_by_label("What changed").fill("Contract slipped")
        dialog.get_by_label("Mark the project").select_option("off_track")
        dialog.get_by_role("button", name="Post update").click()
        page.locator("#updates", has_text="Contract slipped").wait_for()
        out["badge"] = page.locator("#title .pill").inner_text()
        page.get_by_role("button", name="Set target").click()
        picker = page.get_by_role("dialog", name="Due date")
        picker.wait_for()
        picker.get_by_label("Type a date").fill("2032-01-15")
        picker.locator("#dp-preview", has_text="in").wait_for()
        page.keyboard.press("Enter")
        page.locator("#sub", has_text="target").wait_for()
        out["sub"] = page.locator("#sub").inner_text()
        browser.close()
    return out


async def test_a_project_takes_updates_and_a_target(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _project_updates_ui(seeded))
    # Nothing posted yet: no Updates heading over an empty sentence.
    assert out["no_updates"] is False and "Burn-up" in str(out["burn"])
    assert "Write what changed first" in str(out["blank_error"])
    assert out["badge"] == "Off track"
    assert "target" in str(out["sub"]) and "days left" in str(out["sub"])


def _archive_delete_ui(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        ids = {}
        for title in ("Purge me", "Keep me", "Empty me"):
            made = page.request.post(
                f"{base}/api/v1/items", data={"title": title, "is_task": True}, headers=hdr
            ).json()["id"]
            page.request.patch(f"{base}/api/v1/items/{made}", data={"archived": True}, headers=hdr)
            ids[title] = made

        def exists(title: str) -> bool:
            return page.request.get(f"{base}/api/v1/items/{ids[title]}", headers=hdr).status == 200

        page.goto(f"{base}/archive")
        page.locator("tbody tr", has_text="Purge me").wait_for()
        out["removed_in"] = (
            page.locator("tbody tr", has_text="Purge me").locator("td").nth(5).inner_text()
        )
        # Select all ticks every shown row; unticking one leaves the header box half-ticked.
        page.get_by_label("Select all shown").check()
        out["all_picked"] = page.locator("#bulk b").inner_text()
        page.get_by_label("Select Keep me").uncheck()
        out["half"] = page.get_by_label("Select all shown").evaluate("e => e.indeterminate")
        page.locator("#bulk").get_by_role("button", name="Clear").click()
        page.get_by_label("Select Purge me").check()
        page.get_by_role("button", name="Delete for good…").click()
        dialog = page.get_by_role("dialog", name="Delete 1 item for good?")
        dialog.wait_for()
        dialog.get_by_role("button", name="Delete for good").click()
        out["wrong_phrase"] = dialog.locator("#pg-err").inner_text()
        out["still_there"] = exists("Purge me")
        dialog.get_by_role("button", name="Cancel").click()
        out["cancel_kept"] = exists("Purge me")
        page.get_by_role("button", name="Delete for good…").click()
        dialog.get_by_label("Type 1 to confirm").fill("1")
        dialog.get_by_role("button", name="Delete for good").click()
        page.locator("tbody tr", has_text="Purge me").wait_for(state="detached")
        out["purged"] = not exists("Purge me") and exists("Keep me")
        page.get_by_role("button", name="Empty archive…").click()
        empty = page.get_by_role("dialog", name="Empty the archive: delete 2 items for good?")
        empty.wait_for()
        empty.get_by_label("Type 2 to confirm").fill("3")
        empty.get_by_role("button", name="Delete for good").click()
        out["wrong_count"] = empty.locator("#pg-err").inner_text()
        empty.get_by_label("Type 2 to confirm").fill("2")
        empty.get_by_role("button", name="Delete for good").click()
        page.locator("#list .empty").wait_for()
        out["emptied"] = not exists("Keep me") and not exists("Empty me")
        browser.close()
    return out


async def test_archive_deletes_for_good_only_after_the_typed_confirmation(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive_delete_ui(seeded))
    assert "days" in str(out["removed_in"])
    assert out["all_picked"] == "3 selected" and out["half"] is True, out
    # Every permanent delete asks for the same thing: the number of items it removes.
    assert "Type 1 to delete" in str(out["wrong_phrase"]) and out["still_there"] is True
    assert out["cancel_kept"] is True and out["purged"] is True
    assert "Type 2 to delete" in str(out["wrong_count"]) and out["emptied"] is True


def _agent_rules_ui(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/agents")
        deletes = page.get_by_label("Hold deletes and archives by agents")
        deletes.wait_for()
        out["defaults"] = [
            page.get_by_label("Hold agent edits to synced items").is_checked(),
            deletes.is_checked(),
            page.get_by_label("Let agents create local notes freely").is_checked(),
        ]
        deletes.check()
        toast = page.locator(".toast.show", has_text="Rule on: Hold deletes and archives by agents")
        toast.wait_for()
        page.reload()
        page.get_by_label("Hold deletes and archives by agents").wait_for()
        out["persisted"] = page.get_by_label("Hold deletes and archives by agents").is_checked()
        page.route(
            "**/api/v1/agent-rules/*",
            lambda route: (
                route.fulfill(
                    status=403,
                    json={
                        "code": "insufficient_scope",
                        "message": "this key has scope 'write' but the operation needs 'admin'",
                        "details": {"needed": "admin", "actual": "write"},
                    },
                )
                if route.request.method == "PATCH"
                else route.continue_()
            ),
        )
        # A plain click: the page undoes the switch as soon as the server refuses, which
        # uncheck() would report as a click that changed nothing.
        page.get_by_label("Hold deletes and archives by agents").click()
        page.locator("#rules-err", has_text="It needs admin access").wait_for()
        out["rolled_back"] = page.get_by_label("Hold deletes and archives by agents").is_checked()
        browser.close()
    return out


async def test_agent_rules_toggle_persist_and_roll_back_on_failure(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _agent_rules_ui(seeded))
    assert out["defaults"] == [True, False, True]
    assert out["persisted"] is True and out["rolled_back"] is True


def _new_tag_ui(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tags")
        page.get_by_label("New tag", exact=True).wait_for()
        page.get_by_role("button", name="New tag").click()
        out["blank"] = page.locator(".toast.show").last.inner_text()
        page.get_by_label("New tag", exact=True).fill("Fresh Idea")
        page.get_by_role("button", name="New tag").click()
        page.locator("tbody tr", has_text="#fresh-idea").wait_for()
        out["row"] = page.locator("tbody tr", has_text="#fresh-idea").inner_text()
        page.get_by_label("New tag", exact=True).fill("fresh idea")
        page.get_by_role("button", name="New tag").click()
        page.locator(".toast.show", has_text="already exists").wait_for()
        out["rows"] = page.locator("tbody tr", has_text="#fresh-idea").count()
        browser.close()
    return out


async def test_new_tag_creates_an_unused_tag_once(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _new_tag_ui(seeded))
    assert "Type a tag name first" in str(out["blank"])
    assert "#fresh-idea" in str(out["row"]) and out["rows"] == 1


def _comment_composer(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    posted: list[str] = []
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Remote-ish"}, headers=hdr
        ).json()["id"]

        def as_github(route: Any) -> None:
            body = route.fetch().json()
            body.update(source="github", external_id="501", can=item_can("github"))
            route.fulfill(json=body)

        def comments(route: Any) -> None:
            if route.request.method == "POST":
                posted.append(route.request.post_data_json["body"])
                route.fulfill(json={"ok": True})
            else:
                comment = {"author": "Priya", "body": "Hello", "created_at": ""}
                route.fulfill(json={"items": [comment], "next_cursor": None, "limit": 100})

        page.route(f"**/api/ui/items/{made}/view", as_github)
        page.route(f"**/api/v1/items/{made}/comments", comments)
        page.route("**/api/v1/comments", comments)
        page.goto(f"{base}/item/{made}")
        page.locator("#cm-note", has_text="as you").wait_for()
        out["note"] = page.locator("#cm-note").inner_text()
        page.get_by_role("button", name="Comment", exact=True).click()
        out["blank"] = page.locator("#cm-err").inner_text()
        out["posted_blank"] = list(posted)
        page.get_by_label("Comment", exact=True).fill("Looks good")
        page.get_by_role("button", name="Comment", exact=True).click()
        expect(page.get_by_label("Comment", exact=True)).to_have_value("")
        out["posted"] = list(posted)
        out["cleared"] = page.get_by_label("Comment", exact=True).input_value()
        browser.close()
    return out


async def test_the_comment_box_posts_to_the_source_and_refuses_a_blank_comment(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _comment_composer(seeded))
    assert "GitHub" in str(out["note"]) and "Write a comment first" in str(out["blank"])
    assert out["posted_blank"] == [] and out["posted"] == ["Looks good"] and out["cleared"] == ""


def _remote_files(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    guid = "0b8c3d52-6f1e-4a47-9f0a-2b7c1d9e8f10"
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        made = page.request.post(
            f"{base}/api/v1/items", data={"title": "Wallets"}, headers=hdr
        ).json()["id"]

        def azure_files(route: Any) -> None:
            body = route.fetch().json()
            body["source"] = "azure"
            body["remote_attachments"] = [
                {
                    "name": "wallet-flow-v3.png",
                    "size": 860160,
                    "href": f"/api/v1/sources/azure/attachment/{guid}",
                    "from": "azure",
                }
            ]
            route.fulfill(json=body)

        page.route(f"**/api/ui/items/{made}/view", azure_files)
        page.goto(f"{base}/item/{made}")
        link = page.get_by_role("link", name="wallet-flow-v3.png")
        link.wait_for()
        out["href"] = link.get_attribute("href")
        out["rel"] = link.get_attribute("rel")
        out["text"] = page.locator("#remote-att").inner_text()
        page.unroute(f"**/api/ui/items/{made}/view")
        page.reload()
        page.get_by_role("button", name="Add property").wait_for()
        out["local_hidden"] = page.locator("#attachments").is_hidden()
        browser.close()
    return out


async def test_synced_item_files_are_listed_with_their_source_and_open_through_the_proxy(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _remote_files(seeded))
    assert str(out["href"]).startswith("/api/v1/sources/azure/attachment/") and "noopener" in str(
        out["rel"]
    )
    assert "840 KB" in str(out["text"]) and "from Azure DevOps" in str(out["text"])
    assert out["local_hidden"] is True


def _search_sort(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    now = datetime.now(UTC)
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title, days in (("Zebra sortable", 9), ("Yak sortable", 2), ("Xerus sortable", 5)):
            made = page.request.post(
                f"{base}/api/v1/items", data={"title": title, "is_task": True}, headers=hdr
            ).json()["id"]
            page.request.patch(
                f"{base}/api/v1/items/{made}",
                data={"due": (now + timedelta(days=days)).isoformat()},
                headers=hdr,
            )
        page.goto(f"{base}/search?q=sortable")
        page.get_by_label("Sort", exact=True).wait_for()
        page.get_by_label("Sort", exact=True).select_option("due")
        page.wait_for_timeout(200)
        titles = page.locator("#list .title").all_inner_texts()
        out["by_due"] = [t.strip() for t in titles if "sortable" in t]
        out["mark_bg"] = page.locator("mark").first.evaluate(
            "e => getComputedStyle(e).backgroundColor"
        )
        browser.close()
    return out


async def test_search_results_can_be_sorted_by_due_date(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _search_sort(seeded))
    assert out["by_due"] == ["Yak sortable", "Xerus sortable", "Zebra sortable"]
    assert out["mark_bg"] != "rgb(255, 255, 0)"


def _luminance(rgb: str) -> float:
    channels = [int(c) / 255 for c in rgb[rgb.index("(") + 1 : rgb.index(")")].split(",")[:3]]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(fg: str, bg: str) -> float:
    a, b = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def _overdue_banner_contrast(seeded: Seeded) -> dict[str, float]:
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    out: dict[str, float] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for scheme in ("light", "dark"):
            page = browser.new_context(
                viewport={"width": 1280, "height": 900}, color_scheme=scheme
            ).new_page()
            made = page.request.post(
                f"{base}/api/v1/items", data={"title": "Late item", "is_task": True}, headers=hdr
            ).json()["id"]
            page.request.patch(
                f"{base}/api/v1/items/{made}",
                data={"due": (datetime.now(UTC) - timedelta(days=3)).isoformat()},
                headers=hdr,
            )
            page.goto(f"{base}/upcoming?view=month")
            banner = page.locator(".od-line")
            banner.wait_for()
            chip = banner.locator(".due-over")
            chip.wait_for()
            fg = chip.evaluate("e => getComputedStyle(e).color")
            bg = banner.evaluate("e => getComputedStyle(e).backgroundColor")
            out[scheme] = _contrast(fg, bg)
        browser.close()
    return out


async def test_the_overdue_banner_is_readable_in_light_and_dark(seeded: Seeded) -> None:
    ratios = await asyncio.to_thread(_in_browser_thread, lambda: _overdue_banner_contrast(seeded))
    assert ratios["light"] >= 4.5 and ratios["dark"] >= 4.5, ratios


def _dialog_backdrop(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        page.keyboard.press("Control+k")
        page.locator("#palette").wait_for()
        out["backdrop"] = page.evaluate(
            "getComputedStyle(document.getElementById('palette'), '::backdrop').backgroundColor"
        )
        # The theme's own scrim, resolved the same way, so a palette can retune it.
        out["scrim"] = page.evaluate(
            """() => { const probe = document.createElement('div');
              probe.style.background = 'var(--scrim)'; document.body.append(probe);
              const colour = getComputedStyle(probe).backgroundColor;
              probe.remove(); return colour; }"""
        )
        out["scope_pill"] = page.locator("#palette-scope").count()
        out["hint"] = page.locator("#palette-hint").inner_text()
        box = page.locator("#palette").bounding_box()
        assert box is not None
        out["centred"] = abs((box["x"] + box["width"] / 2) - 640) < 4
        page.keyboard.press("Escape")
        page.locator("#palette").wait_for(state="hidden")
        browser.close()
    return out


async def test_the_palette_is_a_centred_modal_with_a_dimmed_backdrop(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialog_backdrop(seeded))
    red, green, blue, alpha = (float(v) for v in str(out["backdrop"])[5:-1].split(","))
    assert out["backdrop"] == out["scrim"], out
    assert max(red, green, blue) < 40 and alpha >= 0.4, out  # dark and dimming, in every palette
    assert out["scope_pill"] == 0, out
    assert out["hint"] == "Type a page name, > for commands, # for tags, @ for people.", out
    assert out["centred"] is True


MOBILE_PAGES = (
    "/today",
    "/inbox",
    "/tasks",
    "/upcoming",
    "/notes",
    "/projects",
    "/tags",
    "/insights",
    "/map",
    "/tree",
    "/activity",
    "/agents",
    "/sources",
    "/archive",
    "/search?q=task",
)


def _mobile_overflow(seeded: Seeded) -> dict[str, int]:
    over: dict[str, int] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        for path in MOBILE_PAGES:
            page.goto(f"{seeded.base_url}{path}")
            page.wait_for_timeout(700)
            extra = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            if extra > 1:
                over[path] = int(extra)
        browser.close()
    return over


async def test_no_page_scrolls_sideways_on_a_phone(seeded: Seeded) -> None:
    assert await asyncio.to_thread(_in_browser_thread, lambda: _mobile_overflow(seeded)) == {}


def _mobile_today(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        made = phone.request.post(
            f"{base}/api/v1/items", data={"title": "Phone late", "is_task": True}, headers=hdr
        ).json()["id"]
        phone.request.patch(
            f"{base}/api/v1/items/{made}",
            data={"due": (datetime.now(UTC) - timedelta(days=2)).isoformat()},
            headers=hdr,
        )
        phone.goto(f"{base}/today")
        phone.locator("#act .row").first.wait_for()
        out["capture_hidden"] = phone.locator("#capture").is_hidden()
        out["row_menu"] = phone.locator("#act [data-menu]").first.is_visible()
        out["circle_visible"] = phone.locator("#act [data-act=done]").first.is_visible()
        out["tabbar"] = phone.locator(".tabbar").is_visible()
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        desktop.goto(f"{base}/today")
        desktop.locator("#act .row").first.wait_for()
        out["desktop_capture"] = desktop.locator("#capture").is_visible()
        out["desktop_buttons"] = desktop.locator("#act [data-menu]").first.is_visible()
        browser.close()
    return out


async def test_mobile_today_has_a_compact_header_and_plain_rows(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _mobile_today(seeded))
    assert out == {
        "capture_hidden": True,
        "row_menu": True,
        "circle_visible": True,
        "tabbar": True,
        "desktop_capture": True,
        "desktop_buttons": True,
    }


def _welcome_layout(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.post(f"{base}/api/v1/items", data={"title": "First"}, headers=hdr)
        page.goto(f"{base}/welcome")
        page.locator(".welcome-steps").wait_for()
        segments = page.locator(".welcome-steps i")
        out["segments"] = segments.count()
        out["filled"] = page.locator(".welcome-steps i.on").count()
        out["preview"] = page.locator(".welcome-preview").inner_text()
        steps_box, preview_box = (
            page.locator(".welcome-grid > div").first.bounding_box(),
            page.locator(".welcome-preview").bounding_box(),
        )
        assert steps_box and preview_box
        out["side_by_side"] = preview_box["x"] > steps_box["x"] + steps_box["width"] - 2
        browser.close()
    return out


async def test_welcome_shows_progress_segments_and_the_morning_preview(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _welcome_layout(seeded))
    assert out["segments"] == 4 and int(out["filled"]) >= 1  # type: ignore[call-overload]
    assert "Things that are late, first" in str(out["preview"]) and out["side_by_side"] is True


def _checkbox_style(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 1280, "height": 900}, color_scheme="dark"
        ).new_page()
        page.request.post(
            f"{base}/api/v1/items", data={"title": "Box me", "is_task": True}, headers=hdr
        )
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        box = open_filter(page).get_by_label("Show done")
        box.wait_for()
        out["appearance"] = box.evaluate("e => getComputedStyle(e).appearance")
        out["unchecked_bg"] = box.evaluate("e => getComputedStyle(e).backgroundColor")
        box.check()
        page.wait_for_timeout(300)
        out["checked_bg"] = box.evaluate("e => getComputedStyle(e).backgroundColor")
        out["hints"] = page.locator("#task-keys").inner_text()
        browser.close()
    return out


async def test_checkboxes_are_themed_not_native_white(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _checkbox_style(seeded))
    assert out["appearance"] == "none"
    assert out["unchecked_bg"] != "rgb(255, 255, 255)" and out["checked_bg"] != out["unchecked_bg"]
    assert "move" in str(out["hints"]) and "complete" in str(out["hints"])


def _inbox_mark_all(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        keep_all = page.locator("#mark-all-read")
        keep_all.wait_for()
        out["button"] = keep_all.inner_text()
        keep_all.click()
        page.locator(".toast.show", has_text="Kept").wait_for()
        keep_all.wait_for(state="hidden")
        # The kept rows fade out first; the empty state takes their place after the fade.
        page.locator(".empty", has_text="All caught up").wait_for()
        out["after"] = page.locator(".empty", has_text="All caught up").count()
        out["sub"] = page.locator("#sub").inner_text()
        browser.close()
    return out


async def test_mark_all_read_keeps_every_pending_agent_change(seeded: Seeded) -> None:
    from notesmcp.security.scope import Actor, acting_as

    agent = Actor(prefix="nmk_agent", label="claude-laptop", scope="write")
    with acting_as(agent):
        await seeded.svc.add_item(title="Agent made this", is_task=True)
        await seeded.svc.add_item(title="And this", is_task=True)
    pending = await seeded.svc.cache.count_unreviewed_changes()
    assert pending >= 2
    out = await asyncio.to_thread(_in_browser_thread, lambda: _inbox_mark_all(seeded))
    assert out["button"] == f"Keep {pending} changes"
    # One empty state, not a subtitle repeating it (B-B7).
    assert out["after"] == 1 and out["sub"] == ""
    assert await seeded.svc.cache.count_unreviewed_changes() == 0


def _empty_states(base_url: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base_url}/tasks")
        page.locator("#list .empty", has_text="No tasks yet").wait_for()
        out["first_use"] = page.locator("#list .empty").inner_text()
        out["connect_href"] = page.get_by_role("link", name="Connect a source").get_attribute(
            "href"
        )
        browser.close()
    return out


async def test_an_empty_workspace_says_what_to_do_next() -> None:
    svc = await _build_aggregator()
    async with LiveServer(create_app(service=svc)) as server:
        out = await asyncio.to_thread(
            _in_browser_thread, lambda: _empty_states(f"http://{server.authority}")
        )
    assert "No tasks yet" in str(out["first_use"]) and "New task" in str(out["first_use"])
    assert out["connect_href"] == "/settings/connect"


def _filter_empty(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        total = page.locator(".task[data-id]").count()
        page.get_by_label("Search tasks").fill("zzzqqq")
        page.locator("#list .empty", has_text="Nothing matches").wait_for()
        out["text"] = page.locator("#list .empty").inner_text()
        page.get_by_role("button", name="Clear filters").click()
        page.wait_for_selector(".task[data-id]")
        out["restored"] = page.locator(".task[data-id]").count() == total
        out["input_cleared"] = page.get_by_label("Search tasks").input_value() == ""
        browser.close()
    return out


async def test_a_filter_that_matches_nothing_says_which_filters_and_clears_them(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _filter_empty(seeded))
    assert "Filters: “zzzqqq”" in str(out["text"])
    assert out["restored"] is True and out["input_cleared"] is True


def _quick_add(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/today")
        page.locator("#act").wait_for()
        page.keyboard.press("c")
        dialog = page.get_by_role("dialog", name="New item")
        dialog.wait_for()
        title = dialog.get_by_label("Title")
        title.fill("Call Sam fri #payments")
        dialog.locator("#ni-chips .chip", has_text="Due").wait_for()
        out["chips"] = dialog.locator("#ni-chips").inner_text()
        dialog.get_by_role("button", name="Undo tag payments").click()
        page.wait_for_timeout(300)
        out["after_undo"] = dialog.locator("#ni-chips").inner_text()
        page.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        # The draft comes back as it was left, the undone tag still undone.
        page.keyboard.press("c")
        dialog.wait_for()
        out["kept"] = dialog.get_by_label("Title").input_value()
        out["kept_chips"] = dialog.locator("#ni-chips").inner_text()
        # An emptied draft is let go: the next opening starts fresh and reads the tag again.
        dialog.get_by_label("Title").fill("")
        page.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        page.keyboard.press("c")
        dialog.wait_for()
        dialog.get_by_label("Title").fill("Call Sam fri #payments")
        dialog.locator("#ni-chips .chip", has_text="Tag").wait_for()
        dialog.get_by_role("button", name="Create", exact=True).click()
        page.locator(".toast.show", has_text="Added").wait_for()
        dialog.wait_for(state="hidden")
        found = page.request.get(
            f"{base}/api/v1/queries/find-items?limit=200", data={}, headers=hdr
        ).json()["items"]
        made = next(i for i in found if i["title"] == "Call Sam")
        out["due_set"] = made["due_at"] is not None
        out["tag"] = page.request.get(f"{base}/api/v1/items/{made['id']}", headers=hdr).json()[
            "tag_names"
        ]
        page.keyboard.press("c")
        dialog.wait_for()
        dialog.get_by_label("Title").fill("Plain thing with no hints")
        out["no_chips"] = dialog.locator("#ni-chips").is_hidden()
        browser.close()
    return out


async def test_quick_add_reads_dates_and_tags_and_each_can_be_undone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _quick_add(seeded))
    assert "Due" in str(out["chips"]) and "Tag payments" in str(out["chips"])
    assert "Tag" not in str(out["after_undo"]) and "Due" in str(out["after_undo"])
    assert out["kept"] == "Call Sam fri #payments" and "Tag" not in str(out["kept_chips"]), out
    assert out["due_set"] is True and out["tag"] == ["payments"] and out["no_chips"] is True, out


def _today_capture(seeded: Seeded) -> dict[str, object]:
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/today")
        page.get_by_label("Quick capture").locator("input").fill("Pay rent tomorrow #home")
        page.keyboard.press("Enter")
        page.locator(".toast.show", has_text="Added: Pay rent").wait_for()
        items = page.request.get(
            f"{base}/api/v1/queries/find-items?limit=200", data={}, headers=hdr
        ).json()["items"]
        made = next(i for i in items if i["title"] == "Pay rent")
        tags = page.request.get(f"{base}/api/v1/items/{made['id']}", headers=hdr).json()[
            "tag_names"
        ]
        browser.close()
    return {"due": made["due_at"] is not None, "tags": tags}


async def test_the_today_capture_box_reads_a_due_day_and_tags(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today_capture(seeded))
    assert out == {"due": True, "tags": ["home"]}


def _palette_groups(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/today")
        page.keyboard.press("Control+k")
        box = page.locator("#palette-input")
        box.fill("write spec")
        page.locator("#palette-list .pal-group", has_text="Top result").wait_for()
        out["groups"] = page.locator("#palette-list .pal-group").all_inner_texts()
        out["first_row"] = page.locator("#palette-list .pal-row").first.inner_text()
        box.fill(">")
        page.locator("#palette-list .pal-group", has_text="Commands").wait_for()
        out["only_commands"] = page.locator("#palette-list .pal-group").all_inner_texts()
        box.fill(">keyboard")
        page.locator("#palette-list .pal-row", has_text="keyboard shortcuts").wait_for()
        page.wait_for_function(
            "() => document.querySelectorAll('#palette-list .pal-row').length === 1"
        ) if False else None
        page.locator("#palette-list .pal-row").nth(1).wait_for(state="detached")
        page.keyboard.press("Enter")
        page.get_by_role("dialog", name="Keyboard shortcuts").wait_for()
        out["ran"] = True
        browser.close()
    return out


async def test_the_palette_has_a_top_result_and_runs_commands_from_the_greater_than_filter(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _palette_groups(seeded))
    assert str(out["groups"][0]) == "Top result"  # type: ignore[index]
    assert (
        "Write spec" in str(out["first_row"])
        and out["only_commands"] == ["Commands"]
        and out["ran"]
    )


def _saved_view_ui(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title in ("Alpha view task", "Beta view task"):
            page.request.post(
                f"{base}/api/v1/items", data={"title": title, "is_task": True}, headers=hdr
            )
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        page.get_by_label("Search tasks").fill("alpha")
        page.get_by_role("button", name="Save view", exact=True).first.click()
        dialog = page.get_by_role("dialog", name="Save this view")
        dialog.wait_for()
        dialog.get_by_role("button", name="Save view").click()
        out["blank"] = dialog.locator("#vd-err").inner_text()
        dialog.get_by_label("Name").fill("Alpha only")
        dialog.get_by_role("button", name="Save view").click()
        page.get_by_role("tab", name="Alpha only").wait_for()
        out["created"] = True
        page.get_by_role("button", name="Save view", exact=True).first.click()
        dialog.get_by_label("Name").fill("alpha only")
        dialog.get_by_role("button", name="Save view").click()
        dialog.locator("#vd-err", has_text="already exists").wait_for()
        out["dup"] = dialog.locator("#vd-err").inner_text()
        out["dialog_stayed_open"] = dialog.is_visible()
        page.keyboard.press("Escape")
        dialog.wait_for(state="hidden")
        # The search runs on the server.
        with page.expect_response(lambda r: "/api/ui/tasks/view" in r.url):
            page.get_by_label("Search tasks").fill("")
        page.get_by_role("tab", name="All open").click()
        page.wait_for_timeout(150)
        out["all_rows"] = page.locator(".task[data-id]").count()
        with page.expect_response(lambda r: "/api/ui/tasks/view" in r.url):
            page.get_by_role("tab", name="Alpha only").click()
        page.wait_for_timeout(150)
        out["view_rows"] = page.locator(".task[data-id]").count()
        out["filter_restored"] = page.get_by_label("Search tasks").input_value()
        page.reload()
        page.get_by_role("tab", name="Alpha only").wait_for()
        out["persisted"] = True
        page.get_by_role("tab", name="Alpha only").focus()
        page.keyboard.press("Delete")
        page.get_by_role("tab", name="Alpha only").wait_for(state="detached")
        out["deleted"] = True
        browser.close()
    return out


async def test_a_tasks_view_can_be_saved_reopened_and_deleted(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _saved_view_ui(seeded))
    assert "Give the view a name" in str(out["blank"]) and "already exists" in str(out["dup"])
    assert out["view_rows"] == 1 and int(out["all_rows"]) > 1  # type: ignore[call-overload]
    assert out["filter_restored"] == "alpha" and out["persisted"] and out["deleted"]


def _display_popover(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    now = datetime.now(UTC)
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for title, days in (("Zeta display", 9), ("Alpha display", 20), ("Mid display", 4)):
            made = page.request.post(
                f"{base}/api/v1/items", data={"title": title, "is_task": True}, headers=hdr
            ).json()["id"]
            page.request.patch(
                f"{base}/api/v1/items/{made}",
                data={"due": (now + timedelta(days=days)).isoformat()},
                headers=hdr,
            )
        page.goto(f"{base}/tasks")
        page.wait_for_selector(".task[data-id]")
        # The search runs on the server.
        with page.expect_response(lambda r: "/api/ui/tasks/view" in r.url):
            page.get_by_label("Search tasks").fill("display")
        pop = page.locator("#display-pop")
        out["closed_first"] = pop.is_hidden()
        page.get_by_role("button", name="Display", exact=True).click()
        pop.wait_for()
        pop.get_by_role("button", name="None", exact=True).click()
        out["sections"] = [h.inner_text() for h in pop.locator("h3").all() if h.is_visible()]
        pop.get_by_role("button", name="Title").click()
        page.wait_for_timeout(200)
        out["by_title"] = [t.strip() for t in page.locator(".task .t-title").all_inner_texts()]
        pop.get_by_role("button", name="Due date").click()
        page.wait_for_timeout(200)
        out["by_due"] = [t.strip() for t in page.locator(".task .t-title").all_inner_texts()]
        page.keyboard.press("Escape")
        out["escape_closed"] = pop.is_hidden()
        out["focus_back"] = page.evaluate("document.activeElement.id") == "open-display"
        page.get_by_role("button", name="Display", exact=True).click()
        page.locator("h1").click()
        out["outside_closed"] = pop.is_hidden()
        browser.close()
    return out


async def test_the_display_popover_orders_tasks_and_closes_like_a_popover(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _display_popover(seeded))
    assert out["closed_first"] is True and out["sections"] == ["Group by", "Order"]
    assert out["by_title"] == ["Alpha display", "Mid display", "Zeta display"]
    assert out["by_due"] == ["Mid display", "Zeta display", "Alpha display"]
    assert (
        out["escape_closed"] is True and out["focus_back"] is True and out["outside_closed"] is True
    )


def _mobile_tasks_sheet(seeded: Seeded) -> dict[str, object]:
    out: dict[str, object] = {}
    hdr = {"X-Requested-With": "NotesMCP"}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        made = phone.request.post(
            f"{base}/api/v1/items", data={"title": "Phone done", "is_task": True}, headers=hdr
        ).json()["id"]
        phone.request.patch(f"{base}/api/v1/items/{made}", data={"done": True}, headers=hdr)
        phone.goto(f"{base}/tasks")
        phone.wait_for_selector(".task[data-id]")
        out["inline_hidden"] = (
            phone.get_by_label("Show done").is_hidden()
            and phone.get_by_label("Assigned to me").is_hidden()
        )
        out["row_checkbox_hidden"] = phone.locator(".task input[type=checkbox]").first.is_hidden()
        phone.get_by_role("button", name="Filter", exact=True).click()
        sheet = phone.get_by_role("dialog", name="Filter and display")
        sheet.wait_for()
        out["has_done"] = sheet.locator("[data-sheet-done]").count() == 1
        sheet.locator("[data-sheet-done]").check()
        phone.wait_for_timeout(400)
        out["shows_done_task"] = phone.locator(".task", has_text="Phone done").count() == 1
        out["save_button"] = sheet.get_by_role("button", name="Save as view").is_visible()
        sheet.get_by_role("button", name="Save as view").click()
        phone.get_by_role("dialog", name="Save this view").wait_for()
        out["save_dialog"] = True
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        desktop.goto(f"{base}/tasks")
        desktop.wait_for_selector(".task[data-id]")
        out["desktop_inline"] = open_filter(desktop).get_by_label("Show done").is_visible()
        first_box = desktop.locator(".task input[type=checkbox]").first
        out["desktop_checkbox_at_rest"] = first_box.is_visible()
        pick(desktop.locator(".task[data-id]").first)
        out["desktop_checkbox_once_picking"] = first_box.is_visible()
        browser.close()
    return out


async def test_mobile_tasks_moves_the_extra_controls_into_the_sheet(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _mobile_tasks_sheet(seeded))
    assert out == {
        "inline_hidden": True,
        "row_checkbox_hidden": True,
        "has_done": True,
        "shows_done_task": True,
        "save_button": True,
        "save_dialog": True,
        "desktop_inline": True,
        "desktop_checkbox_at_rest": False,
        "desktop_checkbox_once_picking": True,
    }


def _complete_repeating(seeded: Seeded, item_id: str) -> str:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.locator('[data-do="done"]').first.click()
        toast = page.locator(".toast.show", has_text="Completed").last
        expect(toast).to_be_visible()
        text = toast.inner_text()
        browser.close()
    return text


async def test_completing_a_repeating_task_names_the_day_its_next_copy_is_due(
    seeded: Seeded,
) -> None:
    task = await seeded.svc.add_item(title="Water plants", is_task=True)
    await seeded.svc.set_repeat(str(task.id), "daily")
    text = await asyncio.to_thread(
        _in_browser_thread, lambda: _complete_repeating(seeded, str(task.id))
    )
    assert "Completed: Water plants. Next one due tomorrow." in text, text
