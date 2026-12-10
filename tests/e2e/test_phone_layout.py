# ruff: noqa: E501, F811
"""Phone layout from the UI scan: Activity filters, Projects rows, Insights empty state, small targets."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.web.app import create_app
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: F401
from tests.web.conftest import _build_aggregator

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

pytestmark = pytest.mark.e2e

PHONE = {"width": 390, "height": 844}
MIN_TARGET = 24

OFF_SCREEN_OR_TINY = """(sel) => [...document.querySelectorAll(sel)].map(e => {
  const r = e.getBoundingClientRect();
  return { id: e.id || e.textContent.trim().slice(0, 20), w: Math.round(r.width), left: Math.round(r.left), right: Math.round(r.right) };
})"""

SMALL_STANDALONE_LINKS = """() => [...document.querySelectorAll('a')]
  .filter(a => !a.closest('li, .md, .empty, #side, nav, .tabbar'))
  .map(a => ({ text: a.textContent.trim().slice(0, 24), h: Math.round(a.getBoundingClientRect().height), w: Math.round(a.getBoundingClientRect().width) }))
  .filter(a => a.w && a.h && a.h < MIN)""".replace("MIN", str(MIN_TARGET))


def _page(pw: Any, base: str, path: str) -> Any:
    browser = _launch(pw)
    page = browser.new_context(viewport=PHONE, has_touch=True).new_page()
    page.goto(f"{base}{path}")
    return browser, page


def _activity(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, base, "/activity")
        page.wait_for_selector("#act-op")
        out = {
            "controls": page.evaluate(OFF_SCREEN_OR_TINY, "#act-op, #act-kind, #act-export"),
            "page_scrolls": page.evaluate("document.documentElement.scrollWidth > innerWidth"),
        }
        browser.close()
    return out


async def test_a01_activity_filters_are_usable_and_on_screen_on_a_phone(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _activity(seeded.base_url))
    assert {c["id"] for c in out["controls"]} == {"act-op", "act-kind", "act-export"}
    for control in out["controls"]:
        assert control["w"] >= 80, control
        assert control["left"] >= 0 and control["right"] <= PHONE["width"], control
    assert out["page_scrolls"] is False


@pytest.fixture
async def with_projects() -> AsyncIterator[str]:
    svc = await _build_aggregator()
    parent = await svc.create_project("Data")
    await svc.create_project("API", parent.id)
    async with LiveServer(create_app(service=svc)) as server:
        yield f"http://{server.authority}"


def _last_row_clear_of_fab(page: Any) -> bool:
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(300)
    last = page.locator("#list tbody tr").last.bounding_box()
    fab = page.locator(".fab").bounding_box()
    return last is not None and fab is not None and last["y"] + last["height"] <= fab["y"]


def _projects(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, base, "/projects")
        page.wait_for_selector("#list tbody tr")
        out = {
            "header_visible": page.locator("#list thead").is_visible(),
            "table_overflows": page.evaluate(
                "(() => { const t = document.querySelector('#list table.grid'); const box = t.parentElement; return t.getBoundingClientRect().right > box.getBoundingClientRect().right + 1 || box.scrollWidth > box.clientWidth + 1; })()"
            ),
            "last_row_clear": _last_row_clear_of_fab(page),
            "source_chips": page.locator("#list .src-tag").count(),
            "small_links": page.evaluate(SMALL_STANDALONE_LINKS),
        }
        browser.close()
    return out


async def test_p01_projects_phone_has_no_header_and_no_sideways_table(with_projects: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _projects(with_projects))
    assert out["header_visible"] is False
    assert out["table_overflows"] is False


async def test_p02_projects_phone_last_row_clears_the_floating_plus(with_projects: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _projects(with_projects))
    assert out["last_row_clear"] is True


async def test_p03_one_source_draws_no_source_chip_on_project_rows(with_projects: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _projects(with_projects))
    assert out["source_chips"] == 0


async def test_p04_project_name_links_are_at_least_24px_tall(with_projects: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _projects(with_projects))
    assert out["small_links"] == []


@pytest.fixture
async def empty_workspace() -> AsyncIterator[str]:
    svc = await _build_aggregator()
    async with LiveServer(create_app(service=svc)) as server:
        yield f"http://{server.authority}"


def _insights(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, base, "/insights")
        page.wait_for_timeout(800)
        out = {
            "empty_cards": page.evaluate(
                "[...document.querySelectorAll('.card, section')].filter(c => c.offsetHeight && c.querySelector('.empty') && c.textContent.includes('No open tasks yet.')).length"
            ),
        }
        browser.close()
    return out


async def test_i01_insights_hides_the_open_work_card_when_nothing_is_open(
    empty_workspace: str,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _insights(empty_workspace))
    assert out["empty_cards"] == 0


def _today_links(base: str) -> list[dict[str, Any]]:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, base, "/today")
        page.wait_for_timeout(600)
        out = page.evaluate(SMALL_STANDALONE_LINKS)
        browser.close()
    return out


async def test_t01_today_standalone_links_are_at_least_24px_tall(empty_workspace: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today_links(empty_workspace))
    assert out == []


@pytest.fixture
async def two_sources() -> AsyncIterator[str]:
    from tests.web.test_unconnected_source import _aggregator_with_unconnected_github

    svc, _ = await _aggregator_with_unconnected_github()
    await svc.add_item(title="Platform handbook")
    async with LiveServer(create_app(service=svc)) as server:
        yield f"http://{server.authority}"


def _tree(base: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, base, "/tree")
        page.wait_for_selector("table.tree-grid tbody tr")
        page.wait_for_timeout(500)
        out = {
            "overflow": page.evaluate(
                "(() => { const t = document.querySelector('table.tree-grid'); const p = t.parentElement; return Math.round(t.getBoundingClientRect().right - p.getBoundingClientRect().right); })()"
            ),
            "small_titles": page.evaluate(
                "[...document.querySelectorAll('table.tree-grid a.title')].map(a => Math.round(a.getBoundingClientRect().height)).filter(h => h < 24)"
            ),
        }
        browser.close()
    return out


async def test_r01_tree_with_two_sources_fits_the_phone_without_scrolling_sideways(
    two_sources: str,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tree(two_sources))
    assert out["overflow"] <= 0


async def test_r02_tree_titles_are_at_least_24px_tall(two_sources: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tree(two_sources))
    assert out["small_titles"] == []


@pytest.fixture
async def with_open_work() -> AsyncIterator[str]:
    svc = await _build_aggregator()
    project = await svc.create_project("Data")
    await svc.create_project("Quiet")
    past = datetime.now(UTC) - timedelta(days=2)
    await svc.add_item(title="Fix export", is_task=True, project_id=project.id, due_at=past)
    await svc.add_item(title="Write docs", is_task=True, project_id=project.id)
    async with LiveServer(create_app(service=svc)) as server:
        yield f"http://{server.authority}"


def _project_figures(base: str, width: int) -> dict[str, str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 844}).new_page()
        page.goto(f"{base}/projects")
        page.wait_for_selector("#list tbody tr")
        page.wait_for_timeout(500)
        out = {
            row.locator("td").first.locator(".link").inner_text(): row.locator(
                "td"
            ).first.inner_text()
            for row in page.locator("#list tbody tr").all()
        }
        browser.close()
    return out


async def test_p05_projects_phone_row_says_what_is_open_and_overdue(with_open_work: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _project_figures(with_open_work, 390))
    assert "2 open" in out["Data"] and "1 overdue" in out["Data"]


async def test_p06_projects_phone_row_with_nothing_open_adds_no_figures(
    with_open_work: str,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _project_figures(with_open_work, 390))
    assert "open" not in out["Quiet"] and "overdue" not in out["Quiet"]


async def test_p07_projects_desktop_row_does_not_repeat_the_columns(with_open_work: str) -> None:
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _project_figures(with_open_work, 1440)
    )
    assert "overdue" not in out["Data"]


async def test_p07b_projects_laptop_row_carries_the_figures_its_hidden_columns_held(
    with_open_work: str,
) -> None:
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _project_figures(with_open_work, 1280)
    )
    assert "2 open" in out["Data"] and "1 overdue" in out["Data"]


VISIBLE_HEADERS = """() => [...document.querySelectorAll('#main thead')]
  .filter(t => t.getBoundingClientRect().height > 0).map(t => t.innerText.trim())"""

# A page, the fold to open first (if any), the table, and the words a row shows without a header.
STACKED_TABLES = [
    ("/sources", None, "#list", "State"),
    ("/insights", None, "#pivot", "Overdue"),
    ("/map", None, "#view", "waits on"),
    ("/today", "#more-today > summary", "#proj", "Overdue"),
]


def _stacked(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser, page = _page(pw, base, "/today")
        for path, fold, table, _words in STACKED_TABLES:
            page.goto(f"{base}{path}")
            if fold:
                page.locator(fold).click()
            expect(page.locator(f"{table} tbody tr").first).to_be_visible()
            out[path] = {
                "headers": page.evaluate(VISIBLE_HEADERS),
                "row": page.locator(f"{table} tbody tr").first.inner_text(),
                "wide": page.evaluate("document.documentElement.scrollWidth") > PHONE["width"],
            }
        browser.close()
    return out


async def test_s01_tables_on_a_phone_name_each_value_instead_of_a_header_row(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _stacked(seeded.base_url))
    for path, _fold, _table, words in STACKED_TABLES:
        assert out[path]["headers"] == [], (path, out[path])
        assert words in out[path]["row"], (path, out[path])
        assert not out[path]["wide"], (path, out[path])
