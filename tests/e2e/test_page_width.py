"""Long content never widens the page, and a table keeps its row actions on screen."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

LONG = (
    "PLA-1000 Investigate the flaky settlement export that fails on the last business day of"
    " every month when the ledger rolls over and the reconciliation job runs twice"
)
WIDE = "() => document.documentElement.scrollWidth - window.innerWidth"
# How far the widest "Longest wait" chip runs past its panel.
CHAIN = """() => {
  const chips = [...document.querySelectorAll(".wait-chain > a")];
  if (!chips.length) return -1;
  const edge = chips[0].closest(".panel").getBoundingClientRect().right;
  return Math.max(...chips.map((c) => Math.round(c.getBoundingClientRect().right - edge)));
}"""


def _widths(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for width in (320, 360, 768, 1024, 1280):
            page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
            for path in ("/map", "/records", "/projects"):
                page.goto(f"{seeded.base_url}{path}")
                page.wait_for_load_state("networkidle")
                out[f"{path} {width}"] = page.evaluate(WIDE)
                if path == "/map":
                    out[f"chain {width}"] = page.evaluate(CHAIN)
            if width >= 1024:
                out[f"projects table {width}"] = page.evaluate(
                    """() => { const t = document.querySelector('#list table');
                      return t.scrollWidth - t.parentElement.clientWidth; }"""
                )
            page.close()
        browser.close()
    return out


async def test_no_page_scrolls_sideways_and_project_actions_stay_on_screen(
    seeded: Seeded,  # noqa: F811
) -> None:
    top = await seeded.svc.create_project("Platform")
    mid = await seeded.svc.create_project("Platform API", parent_id=top.id)
    deep = await seeded.svc.create_project(
        "API reliability Q1 and the settlement work", parent_id=mid.id
    )
    blocker = await seeded.svc.add_item(title=LONG, is_task=True, project_id=deep.id)
    held = await seeded.svc.add_item(
        title=LONG + " follow-up",
        is_task=True,
        project_id=deep.id,
        due_at=datetime.now(UTC) - timedelta(days=9),
    )
    await seeded.svc.add_dependency(blocker.id, held.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _widths(seeded))
    assert out["chain 1280"] != -1, "the map shows no Longest wait chain"
    wide = {key: px for key, px in out.items() if px > 0}
    assert not wide, str(wide)


def _project_menu(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1024, "height": 800}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        row = page.locator("#list tr", has_text="Menu project")
        out = {"inline": row.locator("[data-edit]").is_visible()}
        row.locator("[data-row-more]").click()
        out["choices"] = page.locator("#row-menu [role=menuitem]").all_inner_texts()
        page.locator("#row-menu [role=menuitem]", has_text="Rename").click()
        out["renaming"] = page.locator("form[data-rename] input[name=name]").input_value()
        browser.close()
        return out


async def test_on_a_laptop_project_actions_sit_in_one_menu(seeded: Seeded) -> None:  # noqa: F811
    await seeded.svc.create_project("Menu project")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _project_menu(seeded))
    assert out == {
        "inline": False,
        "choices": ["Rename", "Move", "Archive…"],
        "renaming": "Menu project",
    }
