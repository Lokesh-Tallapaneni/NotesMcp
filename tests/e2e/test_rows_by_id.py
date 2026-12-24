# ruff: noqa: E501, F811
"""Rows update by id: unchanged rows are kept, new rows fade in, finished rows fade out (design B05)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import pick  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _tasks_flow(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        ids = [r.get_attribute("data-id") for r in page.locator(".task[data-id]").all()]
        # tag every row's DOM node so we can tell later whether it was redrawn
        page.evaluate(
            "document.querySelectorAll('.task[data-id]').forEach(function (n) { n.__mine = true; })"
        )
        # complete one row
        first = page.locator(f'.task[data-id="{ids[0]}"]')
        pick(first)
        page.locator("[data-bulk=done]").click()
        page.wait_for_selector(".toast.show")
        expect(page.locator(f'.task[data-id="{ids[0]}"]')).to_have_count(0)
        out["others_kept"] = page.evaluate(
            "Array.from(document.querySelectorAll('.task[data-id]')).every(function (n) { return n.__mine === true; })"
        )
        out["remaining"] = page.locator(".task[data-id]").count()
        # undo: the row comes back as a new node (fades in)
        page.locator(".toast .btn").click()
        expect(page.locator(f'.task[data-id="{ids[0]}"]')).to_have_count(1)
        out["restored_is_new"] = page.evaluate(
            f"document.querySelector('.task[data-id=\"{ids[0]}\"]').__mine !== true"
        )
        out["after_undo"] = page.locator(".task[data-id]").count()
        browser.close()
    return out


async def test_tasks_keep_unchanged_rows_when_one_is_completed_and_undone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks_flow(seeded))
    assert out["others_kept"] is True and out["remaining"] == 2
    assert out["restored_is_new"] is True and out["after_undo"] == 3


def _reconcile_unit(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context().new_page()
        page.goto(f"{seeded.base_url}/today")
        out = page.evaluate("""() => {
          const host = document.createElement('div'); document.body.appendChild(host);
          const row = (k, t) => '<div class="row" data-key="' + k + '">' + t + '</div>';
          NM.reconcile(host, row('a', 'A') + row('b', 'B') + row('c', 'C'));
          const a = host.children[0], b = host.children[1], c = host.children[2];
          NM.reconcile(host, row('a', 'A') + row('c', 'C') + row('d', 'D') + row('b', 'B2'));
          const keys = Array.from(host.children).map(n => n.getAttribute('data-key') + ':' + n.className.replace('row', '').trim());
          return { keys: keys, aSame: host.children[0] === a, cSame: host.children[1] === c, bSame: Array.from(host.children).includes(b) };
        }""")
        browser.close()
    return out


async def test_reconcile_keeps_matching_rows_replaces_changed_ones_and_adds_new_ones(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _reconcile_unit(seeded))
    assert out["aSame"] is True and out["cSame"] is True and out["bSame"] is False
    assert out["keys"][:3] == ["a:", "c:", "d:row-in"] and out["keys"][3].startswith("b:")


def _bulk_replace(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context().new_page()
        page.goto(f"{seeded.base_url}/today")
        out = page.evaluate("""() => {
          const host = document.createElement('div'); document.body.appendChild(host);
          const rows = (prefix, n) => Array.from({length: n}, (_, i) => '<div class="row" data-key="' + prefix + i + '">' + prefix + i + '</div>').join('');
          NM.reconcile(host, rows('a', 30));
          NM.reconcile(host, rows('b', 30));
          const bulk = { total: host.children.length, fading: host.querySelectorAll('.row-out').length, entering: host.querySelectorAll('.row-in').length };
          NM.reconcile(host, rows('b', 28) + rows('c', 1));
          const small = { fading: host.querySelectorAll('.row-out').length, entering: host.querySelectorAll('.row-in').length };
          return { bulk: bulk, small: small };
        }""")
        browser.close()
    return out


async def test_replacing_a_screenful_swaps_in_one_pass_without_fading_rows(seeded: Seeded) -> None:
    """A new search or filter replaces the list at once; old and new rows never coexist (it made the page jump)."""
    out = await asyncio.to_thread(_in_browser_thread, lambda: _bulk_replace(seeded))
    assert out["bulk"] == {"total": 30, "fading": 0, "entering": 0}
    # a handful of changes still fade and enter
    assert out["small"]["fading"] == 2 and out["small"]["entering"] == 1


def _close_gap(seeded: Seeded, reduce: bool) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(reduced_motion="reduce" if reduce else "no-preference")
        page = context.new_page()
        page.goto(f"{seeded.base_url}/today")
        out = page.evaluate("""() => new Promise(resolve => {
          const host = document.createElement('div'); document.body.appendChild(host);
          const row = k => '<div class="row" tabindex="0" data-key="' + k + '" style="height:40px">' + k + '</div>';
          NM.reconcile(host, row('a') + row('b') + row('c'));
          const c = host.children[2]; c.focus();
          NM.reconcile(host, row('a') + row('c'));
          setTimeout(() => resolve({
            rows: host.children.length,
            same: host.children[1] === c,
            sliding: getComputedStyle(c).transform !== 'none',
            focused: document.activeElement === c,
          }), NM.ROW_EXIT_MS + 40);
        })""")
        browser.close()
    return out


@pytest.mark.parametrize("reduce", [False, True])
async def test_rows_below_a_removed_row_slide_up_instead_of_jumping(
    seeded: Seeded, reduce: bool
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _close_gap(seeded, reduce))
    assert out == {"rows": 2, "same": True, "sliding": not reduce, "focused": True}
