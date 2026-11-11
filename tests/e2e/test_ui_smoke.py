"""Browser smoke check: every page loads without console/CSP errors, in both themes and at 390px.

Needs Playwright with Chromium (``uv run playwright install chromium``); skipped otherwise.
Run with ``uv run pytest tests/e2e`` (or ``-m e2e``). The browser runs in a worker thread so the
in-process server keeps its event loop.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import TypeVar

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from notesmcp.web.app import create_app  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e

_IGNORED_ERRORS = ("favicon.ico",)


@dataclass(frozen=True)
class Seeded:
    base_url: str
    note_id: str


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
        yield Seeded(base_url=f"http://{server.authority}", note_id=str(second.id))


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


def _edit_note(seeded: Seeded) -> tuple[int, int, str, str]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{seeded.note_id}")
        resolved = page.locator("a.wikilink").count()
        unresolved = page.locator(".wikilink.unresolved").count()
        page.locator("#item-title").fill("Ship it now")
        page.locator("#item-title").blur()
        page.wait_for_function("document.getElementById('save-state').textContent === 'saved'")
        state = page.locator("#save-state").inner_text()
        page.reload()
        title = page.locator("#item-title").inner_text()
        browser.close()
    return resolved, unresolved, state, title


async def test_note_editing_and_wikilinks_work_in_a_browser(seeded: Seeded) -> None:
    resolved, unresolved, state, title = await asyncio.to_thread(
        _in_browser_thread, lambda: _edit_note(seeded)
    )
    assert (resolved, unresolved) == (1, 1)
    assert state == "saved"
    assert title == "Ship it now"


def _inspect_map(seeded: Seeded) -> dict[str, int]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/map")
        page.wait_for_selector(".map-node")
        out = {
            "nodes": page.locator(".map-node").count(),
            "nested": page.locator(".map-parent .map-children .map-node").count(),
            "arrows": page.locator("path.map-edge.block").count(),
        }
        page.locator(f'.map-node[data-id="{seeded.note_id}"] > .map-head').click()
        out["upstream_traced"] = page.locator(".map-node.trace-up").count()
        out["self_traced"] = page.locator(".map-node.trace-self").count()
        tree_page = browser.new_context().new_page()
        tree_page.goto(f"{seeded.base_url}/tree")
        out["tree_rows"] = tree_page.locator(".tree-row").count()
        browser.close()
    return out


async def test_map_draws_hierarchy_arrows_and_traces(seeded: Seeded) -> None:
    seen = await asyncio.to_thread(_in_browser_thread, lambda: _inspect_map(seeded))
    assert seen["nodes"] == 3
    assert seen["nested"] == 2
    assert seen["arrows"] == 1
    assert (seen["self_traced"], seen["upstream_traced"]) == (1, 1)
    assert seen["tree_rows"] == 3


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
        page.locator(".task[data-id] input[type=checkbox]").first.check()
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
    assert "Nothing here" in str(out["empty"])
