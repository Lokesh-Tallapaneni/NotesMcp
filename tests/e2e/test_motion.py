# ruff: noqa: E501, F811
"""Motion in a real browser (claudedocs/motion-audit.md): sliding tab ink, directional list swap, dialog
exit, attachment viewer, and a refresh when a stale list is switched to."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

PNG = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
).decode()

INK_LEFT = "() => { const e = document.querySelector('#tabs .tab-ink'); return e ? e.getBoundingClientRect().left : null; }"


def _browser(seeded: Seeded, run: Any, *, reduce: bool = False, width: int = 1280) -> Any:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context(
            reduced_motion="reduce" if reduce else "no-preference",
            viewport={"width": width, "height": 900},
        )
        page = ctx.new_page()
        try:
            return run(page)
        finally:
            browser.close()


async def _seed(seeded: Seeded) -> None:
    for title in ("Motion one", "Motion two", "Motion three"):
        await seeded.svc.add_item(title=title, is_task=True)


# --- the tab ink -------------------------------------------------------------------------------------


def _ink_slides(seeded: Seeded) -> dict[str, Any]:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector("#tabs .tab-ink")
        page.wait_for_timeout(300)
        out: dict[str, Any] = {"start": page.evaluate(INK_LEFT)}
        page.evaluate(
            "() => { window.__samples = []; const t = performance.now();"
            " const tick = () => { window.__samples.push(document.querySelector('#tabs .tab-ink').getBoundingClientRect().left);"
            " if (performance.now() - t < 400) requestAnimationFrame(tick); }; tick(); }"
        )
        page.locator('#tabs [data-tab="overdue"]').click()
        page.wait_for_timeout(500)
        out["samples"] = page.evaluate("() => window.__samples")
        out["end"] = page.evaluate(INK_LEFT)
        out["tab_left"] = page.evaluate(
            "() => document.querySelector('#tabs [data-tab=\"overdue\"]').getBoundingClientRect().left"
        )
        out["duration"] = page.evaluate(
            "() => getComputedStyle(document.querySelector('#tabs .tab-ink')).transitionDuration"
        )
        out["plain_underline_hidden"] = page.evaluate(
            "() => getComputedStyle(document.querySelector('#tabs [aria-selected=\"true\"]'), '::after').display"
        )
        return out

    return _browser(seeded, run)


async def test_the_tab_ink_slides_to_the_chosen_tab(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _ink_slides(seeded))
    assert out["end"] != out["start"], out
    assert abs(out["end"] - (out["tab_left"] + 8)) <= 2, (
        out
    )  # rests under the chosen tab, inset 8px
    between = [
        s
        for s in out["samples"]
        if min(out["start"], out["end"]) + 2 < s < max(out["start"], out["end"]) - 2
    ]
    assert between, f"the ink jumped instead of sliding: {out['samples']}"
    assert out["duration"] == "0.18s", out["duration"]
    assert out["plain_underline_hidden"] == "none"


def _ink_reduced(seeded: Seeded) -> dict[str, Any]:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector("#tabs .tab-ink")
        page.wait_for_timeout(200)
        page.locator('#tabs [data-tab="overdue"]').click()
        page.wait_for_timeout(60)
        return {
            "ink": page.evaluate(INK_LEFT),
            "tab_left": page.evaluate(
                "() => document.querySelector('#tabs [data-tab=\"overdue\"]').getBoundingClientRect().left"
            ),
        }

    return _browser(seeded, run, reduce=True)


async def test_with_reduced_motion_the_ink_is_already_there(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _ink_reduced(seeded))
    assert abs(out["ink"] - (out["tab_left"] + 8)) <= 2, out


SHOWN_INK = "() => [...document.querySelectorAll('#tabs .tab-ink')].filter(e => e.getBoundingClientRect().width > 0).length"


INK_TOP = "() => document.querySelector('#tabs .tab-ink').getBoundingClientRect().top"


def _settings_ink(server: Server) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        # Settings asks for a sign-in; without it the page is the login form and has no tabs at all.
        _sign_in(page, server, "profile")
        page.locator("#tabs [aria-selected=true]").wait_for()
        page.wait_for_function(SHOWN_INK.replace(".length", ".length > 0"))
        page.wait_for_timeout(300)
        out: dict[str, Any] = {
            "shown": int(page.evaluate(SHOWN_INK)),
            "vertical": page.evaluate(
                "() => document.querySelector('#tabs .tab-ink').classList.contains('tab-ink-v')"
            ),
            "start": page.evaluate(INK_TOP),
        }
        page.evaluate(
            "() => { window.__samples = []; const t = performance.now();"
            " const tick = () => { window.__samples.push(document.querySelector('#tabs .tab-ink').getBoundingClientRect().top);"
            " if (performance.now() - t < 400) requestAnimationFrame(tick); }; tick(); }"
        )
        page.locator('#tabs [data-tab="keys"]').click()
        page.wait_for_timeout(500)
        out["samples"] = page.evaluate("() => window.__samples")
        out["end"] = page.evaluate(INK_TOP)
        out["tab_top"] = page.evaluate(
            "() => document.querySelector('#tabs [data-tab=\"keys\"]').getBoundingClientRect().top"
        )
        out["chosen_background"] = page.evaluate(
            "() => getComputedStyle(document.querySelector('#tabs [aria-selected=\"true\"]')).backgroundColor"
        )
        out["tab_transition"] = page.evaluate(
            "() => getComputedStyle(document.querySelector('#tabs .tab')).transitionProperty"
        )
        browser.close()
    return out


async def test_settings_slides_a_vertical_ink(
    unlocked: Server,
) -> None:
    wide = await asyncio.to_thread(_in_browser_thread, lambda: _settings_ink(unlocked))
    assert wide["shown"] == 1 and wide["vertical"] is True
    # The wide list's ink slides down to the chosen row instead of the highlight jumping there.
    assert abs(wide["end"] - wide["tab_top"]) <= 2, wide
    between = [
        s
        for s in wide["samples"]
        if min(wide["start"], wide["end"]) + 2 < s < max(wide["start"], wide["end"]) - 2
    ]
    assert between, f"the vertical ink jumped instead of sliding: {wide['samples']}"
    # The ink is the highlight now; the chosen tab draws none of its own.
    assert wide["chosen_background"] in ("rgba(0, 0, 0, 0)", "transparent"), wide
    # The tab keeps the shared press transform with its own colour transitions.
    assert "transform" in wide["tab_transition"], wide


# --- the item page -----------------------------------------------------------------------------------------


def _item_motion(seeded: Seeded, item_id: str) -> dict[str, Any]:
    def run(page: Any) -> dict[str, Any]:
        # The class that fades the page in is dropped right after, so note the animation as it starts.
        page.add_init_script(
            "document.addEventListener('animationstart', e => {"
            " if (e.target.id === 'page') window.__pageAnim = e.animationName; }, true)"
        )
        page.goto(f"{seeded.base_url}/item/{item_id}")
        page.wait_for_selector("#page:not([hidden])")
        page.wait_for_function("() => window.__pageAnim")
        out: dict[str, Any] = {"page_anim": page.evaluate("() => window.__pageAnim")}
        page.wait_for_selector("#hist-tabs .tab-ink", state="attached")
        page.locator("#hist-tabs").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        left = "() => document.querySelector('#hist-tabs .tab-ink').getBoundingClientRect().left"
        out["start"] = page.evaluate(left)
        page.evaluate(
            "() => { window.__samples = []; const t = performance.now();"
            " const tick = () => { window.__samples.push(document.querySelector('#hist-tabs .tab-ink').getBoundingClientRect().left);"
            " if (performance.now() - t < 400) requestAnimationFrame(tick); }; tick(); }"
        )
        page.locator('#hist-tabs [data-hist="agents"]').click()
        out["hist_class"] = page.evaluate("() => document.getElementById('hist').className")
        page.wait_for_timeout(500)
        out["samples"] = page.evaluate("() => window.__samples")
        out["end"] = page.evaluate(left)
        for text in ("First note on it", "Second note on it"):
            page.fill("#cm-text", text)
            page.click("#cm-send")
            row = page.locator("#cm-list [data-key]", has_text=text)
            row.wait_for()
            out[text] = row.evaluate("(r) => r.classList.contains('row-in')")
        return out

    return _browser(seeded, run)


async def test_the_item_page_fades_in_slides_history_and_fades_in_comments(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Moving parts", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _item_motion(seeded, str(item.id)))
    assert out["page_anim"] == "fade-in", out  # the page fades in over its skeleton
    # History's strip was placed when the page showed, so the very first switch slides.
    between = [
        s
        for s in out["samples"]
        if min(out["start"], out["end"]) + 2 < s < max(out["start"], out["end"]) - 2
    ]
    assert out["end"] > out["start"] and between, out
    assert "swap-r" in out["hist_class"], out  # a later tab: the list enters from the right
    # The first comment on a shown thread and the ones after it fade in instead of popping.
    assert out["First note on it"] is True and out["Second note on it"] is True, out


# --- toasts past the cap -----------------------------------------------------------------------------


def _fourth_toast(seeded: Seeded) -> dict[str, Any]:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_function("() => window.NM && NM.toast")
        page.evaluate("() => ['One', 'Two', 'Three', 'Four'].forEach(m => NM.toast(m))")
        out = {
            "first_leaving": page.evaluate(
                "() => document.querySelector('.toast-stack .toast').classList.contains('leaving')"
            )
        }
        page.wait_for_timeout(800)
        out["left"] = page.locator(".toast-stack .toast").all_inner_texts()
        return out

    return dict(_browser(seeded, run))


async def test_the_oldest_toast_leaves_through_its_exit_when_a_fourth_arrives(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _fourth_toast(seeded))
    assert out["first_leaving"] is True, out
    assert [t.split("\n")[0] for t in out["left"]] == ["Two", "Three", "Four"], out


# --- the list swap and the stale refresh ---------------------------------------------------------------


def _swap_and_refresh(seeded: Seeded) -> dict[str, Any]:
    def run(page: Any) -> dict[str, Any]:
        calls: list[str] = []
        page.on("request", lambda r: calls.append(r.url) if "/api/ui/tasks/view" in r.url else None)
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector("#tabs .tab-ink")
        page.wait_for_timeout(300)
        out: dict[str, Any] = {}
        before = len(calls)
        page.locator('#tabs [data-tab="overdue"]').click()
        out["class_after_click"] = page.evaluate("() => document.getElementById('list').className")
        page.wait_for_timeout(500)
        out["class_after"] = page.evaluate("() => document.getElementById('list').className")
        out["fresh_switch_fetches"] = len(calls) - before
        page.evaluate(
            "() => { const real = Date.now.bind(Date); Date.now = () => real() + 31000; }"
        )
        before = len(calls)
        page.locator('#tabs [data-tab="all"]').click()
        page.wait_for_timeout(600)
        out["stale_switch_fetches"] = len(calls) - before
        out["back_class"] = page.evaluate("() => document.getElementById('list').className")
        return out

    return _browser(seeded, run)


async def test_a_tab_switch_swaps_the_list_and_refreshes_only_a_stale_one(seeded: Seeded) -> None:
    await _seed(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _swap_and_refresh(seeded))
    assert "swap-r" in out["class_after_click"], out  # a later tab: the list enters from the right
    assert "swap-" not in out["class_after"], out  # and the class does not linger
    assert out["fresh_switch_fetches"] == 0, out
    assert out["stale_switch_fetches"] >= 1, out


# --- dialogs ---------------------------------------------------------------------------------------------


def _dialog_exit(seeded: Seeded, reduce: bool) -> dict[str, Any]:
    def state(page: Any, dialog: str) -> dict[str, Any]:
        return page.evaluate(
            "(id) => ({ open: document.getElementById(id).open, closing: document.getElementById(id).classList.contains('closing') })",
            dialog,
        )

    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector("#keymap", state="attached")
        page.wait_for_timeout(200)
        page.keyboard.press("?")
        page.wait_for_function("() => document.getElementById('keymap').open")
        page.wait_for_timeout(250)
        page.keyboard.press("Escape")
        page.wait_for_timeout(40)
        mid = state(page, "keymap")
        page.wait_for_timeout(400)
        end = state(page, "keymap")
        page.keyboard.press("?")
        page.wait_for_function("() => document.getElementById('keymap').open")
        reopened = page.evaluate("() => document.getElementById('keymap').open")
        # the command palette is used many times a day: it closes at once, with or without the preference
        page.keyboard.press("Escape")
        page.wait_for_timeout(450)
        page.keyboard.press("Control+k")
        page.wait_for_function("() => document.getElementById('palette').open")
        page.keyboard.press("Escape")
        page.wait_for_timeout(40)
        palette = state(page, "palette")
        return {"mid": mid, "end": end, "reopened": reopened, "palette": palette}

    return _browser(seeded, run, reduce=reduce)


async def test_escape_closes_a_dialog_through_a_short_exit(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialog_exit(seeded, False))
    assert out["mid"] == {"open": True, "closing": True}, out
    assert out["end"] == {"open": False, "closing": False}, out
    assert out["reopened"] is True, out
    assert out["palette"] == {"open": False, "closing": False}, out


async def test_with_reduced_motion_a_dialog_closes_at_once(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _dialog_exit(seeded, True))
    assert out["mid"] == {"open": False, "closing": False}, out
    assert out["reopened"] is True, out


# --- the attachment viewer -------------------------------------------------------------------------------


async def test_the_viewer_opens_steps_and_closes_with_motion(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Has files", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _viewer_upload_and_run(seeded, str(item.id))
    )
    assert out["open_anim"] == "open", out
    assert out["step_anim"] == "next" and out["back_anim"] == "prev", out
    assert out["zoom_anim"] is None, out  # zooming must not replay the entrance
    assert out["closing_class"] is True, out
    assert out["gone"] is True and out["scroll_restored"] is True, out


def _viewer_upload_and_run(seeded: Seeded, item_id: str) -> dict[str, Any]:
    def upload(page: Any) -> dict[str, Any]:
        page.goto(f"{seeded.base_url}/item/{item_id}")
        for name in ("a.png", "b.png"):
            page.evaluate(
                "async ([id, name, b64]) => { await fetch('/api/v1/items/' + id + '/attachments', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ file_name: name, content_base64: b64 }) }); }",
                [item_id, name, PNG],
            )
        return _viewer_run(seeded, item_id, page)

    return _browser(seeded, upload)


def _viewer_run(seeded: Seeded, item_id: str, page: Any) -> dict[str, Any]:
    page.goto(f"{seeded.base_url}/item/{item_id}")
    page.wait_for_selector("[data-att-open]")
    out: dict[str, Any] = {}
    anim = "() => document.querySelector('#viewer .v-stage').getAttribute('data-anim')"
    page.locator("[data-att-open]").first.click()
    page.wait_for_selector("#viewer")
    out["open_anim"] = page.evaluate(anim)
    page.wait_for_timeout(300)
    page.locator("[data-v-step='1']").click()
    out["step_anim"] = page.evaluate(anim)
    page.wait_for_timeout(300)
    page.locator("[data-v-step='-1']").click()
    out["back_anim"] = page.evaluate(anim)
    page.wait_for_timeout(300)
    page.locator("[data-v-zoom='1']").click()
    out["zoom_anim"] = page.evaluate(anim)
    page.locator("#v-close").click()
    out["closing_class"] = page.evaluate(
        "() => { const v = document.getElementById('viewer'); return v ? v.classList.contains('closing') : 'gone'; }"
    )
    page.wait_for_timeout(500)
    out["gone"] = page.evaluate("() => !document.getElementById('viewer')")
    out["scroll_restored"] = page.evaluate("() => document.body.style.overflow === ''")
    return out


# --- segmented controls ------------------------------------------------------------------------------------


def _seg(seeded: Seeded) -> dict[str, Any]:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{seeded.base_url}/map")
        page.wait_for_selector(".seg .seg-thumb")
        page.wait_for_timeout(300)
        left = "() => document.querySelector('.seg .seg-thumb').getBoundingClientRect().left"
        out: dict[str, Any] = {"start": page.evaluate(left)}
        page.locator(".seg [data-view='list']").click()
        page.wait_for_timeout(450)
        out["end"] = page.evaluate(left)
        out["button_left"] = page.evaluate(
            "() => document.querySelector('.seg [data-view=\"list\"]').getBoundingClientRect().left"
        )
        out["pressed_background"] = page.evaluate(
            "() => getComputedStyle(document.querySelector('.seg [data-view=\"list\"]')).backgroundColor"
        )
        return out

    return _browser(seeded, run)


async def test_a_segmented_control_slides_its_thumb(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _seg(seeded))
    assert out["end"] > out["start"], out
    assert abs(out["end"] - out["button_left"]) <= 2, out
    assert out["pressed_background"] in ("rgba(0, 0, 0, 0)", "transparent"), out


# --- the last row leaving ------------------------------------------------------------------------------

WATCH_EXITS = """() => {
  window.__rowOuts = 0;
  new MutationObserver(rs => rs.forEach(r => {
    if (r.target.classList && r.target.classList.contains('row-out')) window.__rowOuts++;
  })).observe(document.getElementById('act'), { subtree: true, attributes: true, attributeFilter: ['class'] });
}"""


def _complete_the_last_act_row(seeded: Seeded) -> dict[str, Any]:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{seeded.base_url}/today")
        row = page.locator("#act .row", has_text="Only one due")
        row.wait_for()
        page.evaluate(WATCH_EXITS)
        row.get_by_role("button", name="Complete: Only one due").click()
        expect(page.locator("#act .empty")).to_be_visible()
        return {
            "exits": page.evaluate("() => window.__rowOuts"),
            "rows": page.locator("#act .row").count(),
        }

    return dict(_browser(seeded, run))


async def test_completing_the_last_task_on_today_fades_it_out(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Only one due", is_task=True, due_at=datetime.now(UTC))
    out = await asyncio.to_thread(_in_browser_thread, lambda: _complete_the_last_act_row(seeded))
    assert out["exits"] >= 1 and out["rows"] == 0, out
