# ruff: noqa: E501, F811
"""The Tasks board: empty columns shrink to their header, columns share the width, titles read as titles (review LISTS-12)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import open_display  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

MEASURE = """() => {
  const box = (sel) => document.querySelector(sel).getBoundingClientRect();
  const board = box('.board');
  const cols = [...document.querySelectorAll('.board-col')];
  const title = document.querySelector('.board-card .title');
  return {
    board_width: board.width,
    used_width: cols.reduce((sum, c) => sum + c.getBoundingClientRect().width, 0) + 12 * (cols.length - 1),
    todo_height: box('[data-col="todo"]').height,
    doing: box('[data-col="doing"]'),
    head_height: document.querySelector('[data-col="doing"] .board-head').getBoundingClientRect().height,
    underline: getComputedStyle(title).textDecorationLine,
  };
}"""


def _board(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tasks")
        page.wait_for_selector(".task[data-id]")
        open_display(page).locator('#group [data-g="status"]').click()
        page.locator('#layout [data-layout="board"]').click()
        page.wait_for_selector(".board-card")
        out["rest"] = page.evaluate(MEASURE)
        # While a card is dragged an empty column opens room to drop into.
        page.locator(".board-card").first.dispatch_event(
            "dragstart", {"dataTransfer": page.evaluate_handle("new DataTransfer()")}
        )
        out["dragging_doing_height"] = page.evaluate(
            "document.querySelector('[data-col=\"doing\"]').getBoundingClientRect().height"
        )
        page.locator(".board-card").first.dispatch_event("dragend")
        browser.close()
    return out


async def test_the_tasks_board_draws_empty_columns_slim_and_titles_plain(seeded: Seeded) -> None:
    for i in range(4):
        await seeded.svc.add_item(title=f"Board task {i}", is_task=True)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _board(seeded))
    rest = out["rest"]
    assert rest["used_width"] >= rest["board_width"] - 2
    assert rest["doing"]["height"] <= rest["head_height"] + 4
    assert rest["doing"]["width"] < 240
    assert rest["underline"] == "none"
    assert out["dragging_doing_height"] >= rest["head_height"] + 40
