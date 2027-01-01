# ruff: noqa: E501, F811
"""Quick add in a real browser: the Today box and the New item dialog share one guarded pipeline.

Scenario ids (S01...) match claudedocs/design/A01-quick-add-pipeline.md.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e

CREATE = "**/api/v1/items"


def _items_titled(page: Any, title: str) -> list[dict[str, Any]]:
    got = page.evaluate(
        """async () => {
            const r = await (await fetch("/api/v1/queries/find-items?limit=200&with_status=true")).json();
            return r.items.map((i) => ({ ...i, status: (r.statuses || {})[i.id]?.status }));
        }"""
    )
    return [i for i in got if i["title"] == title]


def _json(page: Any, path: str) -> Any:
    return page.evaluate("async (p) => (await fetch(p)).json()", path)


def _slow_creates(page: Any, seconds: float = 1.0) -> list[str]:
    """Delay every create and record the request methods seen on the create URL."""
    seen: list[str] = []

    def handler(route: Any) -> None:
        if route.request.method == "POST":
            seen.append("POST")
            time.sleep(seconds)
        route.continue_()

    page.route(CREATE, handler)
    return seen


def _open_today(seeded: Seeded, width: int = 1280) -> tuple[Any, Any, Any]:
    pw = sync_api.sync_playwright().start()
    browser = _launch(pw)
    page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
    page.goto(f"{seeded.base_url}/today")
    page.wait_for_selector("#capture-input")
    return pw, browser, page


def _s01_s06_s12(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    pw, browser, page = _open_today(seeded)
    try:
        # S01: Enter twice in a hurry on a slow server -> one item
        posts = _slow_creates(page)
        page.fill("#capture-input", "Buy milk")
        page.keyboard.press("Enter")
        # S12: while the request is in flight the input keeps focus and the form says it is busy
        # One evaluate: the route handler's sleep can land between two Playwright calls.
        during = page.evaluate(
            "({ focus: document.activeElement.id, busy: document.getElementById('capture')"
            ".getAttribute('aria-busy'), readOnly: document.getElementById('capture-input').readOnly })"
        )
        out["focus_while_busy"] = during["focus"]
        out["aria_busy_during"] = during["busy"]
        out["read_only_during"] = during["readOnly"]
        page.keyboard.press("Enter")
        page.wait_for_selector(".toast.show")
        out["aria_busy_after"] = page.get_attribute("#capture", "aria-busy")
        out["read_only_after"] = page.evaluate("document.getElementById('capture-input').readOnly")
        out["input_after"] = page.input_value("#capture-input")
        out["posts"] = len(posts)
        out["milk"] = len(_items_titled(page, "Buy milk"))
        page.unroute(CREATE)

        # S06: a dated, tagged, prioritised capture is one request and one log entry
        requests: list[str] = []
        page.on(
            "request",
            lambda r: (
                requests.append(f"{r.method} {r.url.split('/api/v1')[-1]}")
                if "/api/v1/" in r.url and r.method != "GET"
                else None
            ),
        )
        page.fill("#capture-input", "Call Sam fri #payments !high")
        with page.expect_response(
            lambda r: r.url.endswith("/api/v1/items") and r.request.method == "POST"
        ):
            page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        sam = _items_titled(page, "Call Sam")
        out["sam_count"] = len(sam)
        if sam:
            item = sam[0]
            out["sam_due"] = item["due_at"] is not None
            out["sam_task"] = item["is_task"]
            out["sam_view"] = _json(page, f"/api/ui/items/{item['id']}/view")
            events = _json(page, "/api/v1/changes?limit=50")["items"]
            out["sam_ops"] = [e["op"] for e in events if e["item_id"] == item["id"]]
        out["writes"] = [r for r in requests if r.startswith(("POST /items", "PATCH"))]
    finally:
        browser.close()
        pw.stop()
    return out


async def test_s01_s06_s12_today_box_is_guarded_one_call_and_keeps_focus(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _s01_s06_s12(seeded))
    assert out["posts"] == 1 and out["milk"] == 1, out
    assert out["focus_while_busy"] == "capture-input"
    assert out["aria_busy_during"] == "true" and out["read_only_during"] is True
    assert out["aria_busy_after"] is None and out["read_only_after"] is False
    assert out["input_after"] == ""
    assert out["sam_count"] == 1 and out["sam_due"] is True and out["sam_task"] is True
    assert out["sam_view"]["priority"] == "high"
    assert "payments" in str(out["sam_view"])
    assert out["sam_ops"] == ["add_item"]
    assert out["writes"] == ["POST /items"], out["writes"]


def _s03(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    pw, browser, page = _open_today(seeded)
    try:
        state = {"calls": 0}

        def handler(route: Any) -> None:
            if route.request.method == "POST":
                state["calls"] += 1
                if state["calls"] == 1:
                    route.abort()
                    return
            route.continue_()

        page.route(CREATE, handler)
        page.fill("#capture-input", "Retry me")
        page.keyboard.press("Enter")
        page.wait_for_selector(".toast.show")
        out["text_kept"] = page.input_value("#capture-input")
        out["busy_cleared"] = page.get_attribute("#capture", "aria-busy")
        page.keyboard.press("Enter")
        expect(page.locator("#capture-input")).to_have_value("")
        out["items"] = len(_items_titled(page, "Retry me"))
        out["calls"] = state["calls"]
    finally:
        browser.close()
        pw.stop()
    return out


async def test_s03_a_failed_capture_keeps_the_text_and_a_retry_makes_one_item(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _s03(seeded))
    assert out == {"text_kept": "Retry me", "busy_cleared": None, "items": 1, "calls": 2}


def _dialog(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    pw, browser, page = _open_today(seeded)
    try:
        # S10: double click Create on a slow server
        _slow_creates(page, 0.5)
        page.keyboard.press("c")
        dlg = page.locator("#new-item")
        dlg.wait_for()
        dlg.locator("input[name=title]").fill("Dialog once")
        create = dlg.get_by_role("button", name="Create", exact=True)
        create.dblclick()
        dlg.wait_for(state="hidden")
        page.wait_for_selector(".toast.show")
        out["once"] = len(_items_titled(page, "Dialog once"))
        page.unroute(CREATE)

        # S11: a server failure shows inline, keeps the dialog open, and a retry makes one item
        state = {"calls": 0}

        def handler(route: Any) -> None:
            if route.request.method == "POST":
                state["calls"] += 1
                if state["calls"] == 1:
                    route.fulfill(
                        status=500,
                        content_type="application/json",
                        body='{"code":"internal","message":"boom"}',
                    )
                    return
            route.continue_()

        page.route(CREATE, handler)
        page.wait_for_timeout(700)
        page.keyboard.press("c")
        dlg.wait_for()
        dlg.locator("input[name=title]").fill("Dialog retry")
        dlg.get_by_role("button", name="Create", exact=True).click()
        expect(dlg.locator("[data-err]")).not_to_have_text("")
        out["err_text"] = dlg.locator("[data-err]").inner_text()
        out["still_open"] = dlg.is_visible()
        out["title_kept"] = dlg.locator("input[name=title]").input_value()
        dlg.get_by_role("button", name="Create", exact=True).click()
        dlg.wait_for(state="hidden")
        out["retry"] = len(_items_titled(page, "Dialog retry"))
    finally:
        browser.close()
        pw.stop()
    return out


async def test_s10_s11_the_dialog_creates_once_and_survives_a_failure(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialog(seeded))
    assert out["once"] == 1, out
    assert out["err_text"] and out["still_open"] is True
    assert out["title_kept"] == "Dialog retry"
    assert out["retry"] == 1


def _new_from(seeded: Seeded, path: str, button: str | None, title: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}{path}")
        page.wait_for_load_state("networkidle")
        if button is None:
            page.keyboard.press("c")
        else:
            page.get_by_role("button", name=button).first.click()
        dlg = page.locator("#new-item")
        dlg.wait_for(state="visible")
        out: dict[str, Any] = {
            "heading": dlg.locator("h2").inner_text(),
            "kind": dlg.locator("input[name=kind]:checked").get_attribute("value"),
        }
        dlg.locator("input[name=title]").fill(title)
        dlg.locator("input[name=title]").press("Enter")
        toast = page.locator(".toast-stack .toast").last
        toast.wait_for()
        out["toast"] = toast.inner_text()
        (made,) = _items_titled(page, title)
        out["is_task"] = made["is_task"]
        if path == "/notes":
            page.locator("main").get_by_text(title).first.wait_for()
            out["listed"] = True
        browser.close()
        return out


@pytest.mark.parametrize(
    ("path", "button", "kind"),
    [
        ("/notes", "New note", "note"),
        ("/notes", None, "note"),
        ("/today", None, "task"),
    ],
)
async def test_the_new_item_dialog_starts_on_the_kind_its_page_asked_for(
    seeded: Seeded, path: str, button: str | None, kind: str
) -> None:
    title = f"Kind check {kind} {path} {button}"
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _new_from(seeded, path, button, title)
    )
    assert out["kind"] == kind
    assert out["is_task"] is (kind == "task")
    if kind == "note":
        assert out["heading"] == "New note"
        assert out["toast"].startswith(f"Added to Notes: {title}")
        assert out["listed"] is True


def _complete_from_tasks(seeded: Seeded, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        row = page.locator('.task[data-id]:has-text("Write spec")')
        row.wait_for()
        circle = row.locator("button.status-btn")
        out: dict[str, Any] = {"label": circle.get_attribute("aria-label")}
        box = circle.bounding_box()
        out["size"] = (box["width"], box["height"]) if box else None
        circle.click()
        toast = page.locator(".toast-stack .toast").last
        toast.wait_for()
        out["toast"] = toast.inner_text()
        out["url"] = page.url
        (made,) = _items_titled(page, "Write spec")
        out["status"] = made["status"]
        toast.get_by_role("button", name="Undo").click()
        page.wait_for_timeout(500)
        (back,) = _items_titled(page, "Write spec")
        out["status_after_undo"] = back["status"]
        browser.close()
        return out


@pytest.mark.parametrize("width", [1280, 390])
async def test_the_tasks_status_circle_completes_the_task_with_undo(
    seeded: Seeded, width: int
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _complete_from_tasks(seeded, width))
    assert out["label"] == "Complete: Write spec"
    assert out["size"] is not None and min(out["size"]) >= 24
    assert out["toast"].startswith("Completed: Write spec")
    assert out["url"].endswith("/tasks")
    assert out["status"] == "done"
    assert out["status_after_undo"] != "done"


def _notes_reader(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/notes")
        page.locator("#note-pane .note-title").wait_for()
        out: dict[str, Any] = {"first": page.locator("#note-pane .note-title").inner_text()}
        page.locator("#filter").fill("zzzz-nothing")
        expect(page.locator("#note-list .empty")).to_be_visible()
        page.wait_for_timeout(300)
        out["pane_on_no_match"] = page.locator("#note-pane .note-title").inner_text()
        page.locator("#filter").fill("")
        page.locator("#note-pane .note-title").wait_for()
        out["pane_after_clear"] = page.locator("#note-pane .note-title").inner_text()
        page.get_by_role("button", name="New note").first.click()
        dlg = page.locator("#new-item")
        dlg.locator("input[name=title]").fill("Fresh reader note")
        dlg.locator("input[name=title]").press("Enter")
        expect(page.locator("#note-pane .note-title")).to_have_text("Fresh reader note")
        out["url"] = page.url
        out["current"] = page.locator('#note-list [aria-current="true"]').inner_text()
        browser.close()
        return out


async def test_the_notes_reader_follows_the_list(seeded: Seeded) -> None:
    for title in ("Reader alpha", "Reader beta"):
        await seeded.svc.add_item(title=title, is_task=False, body="Some text.")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _notes_reader(seeded))
    assert out["pane_on_no_match"] == out["first"], "a search that finds nothing takes nothing away"
    assert out["pane_after_clear"] == out["first"]
    assert "note=" in out["url"]
    assert out["current"].startswith("Fresh reader note")


def _headings_while_switching(seeded: Seeded, path: str, button: str | None) -> list[str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}{path}")
        page.wait_for_load_state("networkidle")
        if button is None:
            page.keyboard.press("c")
        else:
            page.get_by_role("button", name=button).first.click()
        dlg = page.locator("#new-item")
        dlg.wait_for(state="visible")
        seen = [dlg.locator("h2").inner_text()]
        for kind in ("task", "note"):
            dlg.locator(f"input[name=kind][value={kind}]").check()
            seen.append(dlg.locator("h2").inner_text())
        browser.close()
    return seen


@pytest.mark.parametrize(
    ("path", "button", "seen"),
    [
        ("/notes", "New note", ["New note", "New task", "New note"]),
        ("/today", None, ["New item", "New item", "New item"]),
    ],
)
async def test_the_dialog_title_follows_the_kind_chosen_in_it(
    seeded: Seeded, path: str, button: str | None, seen: list[str]
) -> None:
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _headings_while_switching(seeded, path, button)
    )
    assert out == seen


def _draft_kept(seeded: Seeded) -> dict[str, Any]:
    pw, browser, page = _open_today(seeded)
    try:
        dlg = page.locator("#new-item")
        page.keyboard.press("c")
        dlg.wait_for()
        dlg.locator("input[name=title]").fill("Half typed")
        page.keyboard.press("Escape")
        dlg.wait_for(state="hidden")
        page.keyboard.press("c")
        dlg.wait_for()
        out: dict[str, Any] = {"after_escape": dlg.locator("input[name=title]").input_value()}
        dlg.get_by_role("button", name="Create", exact=True).click()
        dlg.wait_for(state="hidden")
        page.keyboard.press("c")
        dlg.wait_for()
        out["after_save"] = dlg.locator("input[name=title]").input_value()
        page.keyboard.press("Escape")
        dlg.wait_for(state="hidden")
        page.keyboard.press("c")
        dlg.wait_for()
        out["after_empty_close"] = dlg.locator("input[name=title]").input_value()
    finally:
        browser.close()
        pw.stop()
    return out


async def test_closing_the_dialog_keeps_what_was_typed_until_it_is_saved(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _draft_kept(seeded))
    assert out == {"after_escape": "Half typed", "after_save": "", "after_empty_close": ""}


# Presses C as the dialog goes, before the browser sends its close event.
_REOPEN_AT_ONCE = """() => {
  const dlg = document.getElementById("new-item");
  new MutationObserver((_, seen) => {
    if (dlg.open) return;
    seen.disconnect();
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "c", bubbles: true }));
    document.body.dataset.reopened = dlg.querySelector("input[name=title]").value;
  }).observe(dlg, { attributes: true, attributeFilter: ["open"] });
}"""


def _reopened_at_once(seeded: Seeded, button: str) -> str | None:
    pw, browser, page = _open_today(seeded)
    try:
        dlg = page.locator("#new-item")
        page.keyboard.press("c")
        dlg.locator("input[name=title]").fill("Typed once")
        page.evaluate(_REOPEN_AT_ONCE)
        dlg.get_by_role("button", name=button, exact=True).click()
        page.wait_for_selector("body[data-reopened]")
        title: str | None = page.get_attribute("body", "data-reopened")
    finally:
        browser.close()
        pw.stop()
    return title


@pytest.mark.parametrize(("button", "title"), [("Cancel", "Typed once"), ("Create", "")])
async def test_a_dialog_reopened_at_once_keeps_only_unsaved_text(
    seeded: Seeded, button: str, title: str
) -> None:
    seen = await asyncio.to_thread(_in_browser_thread, lambda: _reopened_at_once(seeded, button))
    assert seen == title


def _undo_capture(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list").wait_for()
        page.keyboard.press("c")
        dialog = page.get_by_role("dialog", name="New item")
        dialog.wait_for()
        dialog.get_by_label("Title").fill("Typo capture")
        dialog.get_by_role("button", name="Create", exact=True).click()
        row = page.locator(".task", has_text="Typo capture")
        row.wait_for()
        page.locator(".toast.show", has_text="Typo capture").get_by_role(
            "button", name="Undo"
        ).click()
        expect(
            page.locator(".toast.show", has_text="Removed: Typo capture. It is in Archive.")
        ).to_be_visible()
        expect(row).to_have_count(0)
        out["archived"] = [i.get("archived") for i in _items_titled(page, "Typo capture")]
        browser.close()
    return out


async def test_undoing_a_capture_takes_the_row_off_every_open_list(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _undo_capture(seeded))
    assert out["archived"] in ([], [True])


def _create_from_palette_and_search(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list").wait_for()
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("Call Sam about the qzx invoice #billing")
        offer = page.locator(
            "#palette-list .pal-row",
            has_text="Create task “Call Sam about the qzx invoice #billing”",
        )
        offer.wait_for()
        out["rows"] = page.locator("#palette-list .pal-row").all_inner_texts()
        offer.click()
        expect(
            page.locator(".toast.show", has_text="Call Sam about the qzx invoice")
        ).to_be_visible()
        made = _items_titled(page, "Call Sam about the qzx invoice")
        # Found by the title without "#billing": the tag word was read as a tag, as quick add reads it.
        out["palette_made"] = [(i.get("is_task"), len(i.get("tag_ids") or [])) for i in made]
        # A filter is a search, not a title: nothing is offered.
        page.keyboard.press("Control+k")
        page.locator("#palette-input").fill("tag:nosuchtagqzx")
        page.wait_for_timeout(600)
        out["filter_offer"] = page.locator("#palette-list .pal-row", has_text="Create task").count()
        page.keyboard.press("Escape")
        # The search page's empty answer offers the same.
        page.goto(f"{seeded.base_url}/search?q=Paint%20the%20qzx%20fence")
        button = page.get_by_role("button", name="Create task “Paint the qzx fence”")
        button.click()
        expect(page.locator(".toast.show", has_text="Paint the qzx fence")).to_be_visible()
        out["search_made"] = len(_items_titled(page, "Paint the qzx fence"))
        browser.close()
    return out


async def test_the_palette_and_an_empty_search_create_what_was_typed(seeded: Seeded) -> None:
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _create_from_palette_and_search(seeded)
    )
    # Create is the last entry before the Search page link ("See all results for …"), which may
    # still be on its way when the rows are read.
    rows = [r for r in out["rows"] if not r.startswith("See all results")]
    assert rows[-1].startswith("Create task"), out["rows"]
    assert out["palette_made"] == [(True, 1)], out
    assert out["filter_offer"] == 0
    assert out["search_made"] == 1
