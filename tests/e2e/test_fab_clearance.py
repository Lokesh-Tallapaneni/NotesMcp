"""One primary add per screen, and the + never covers a control, title or due text at rest."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Visible controls, titles and due text whose box meets the + button's box.
UNDER_FAB = """() => {
  const fab = document.querySelector('.fab');
  if (!fab || !fab.getBoundingClientRect().width) return null;
  const f = fab.getBoundingClientRect();
  return [...document.querySelectorAll('#main :is(a, button, .title, .due-over, select, input)')]
    .filter((e) => {
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height || getComputedStyle(e).visibility === 'hidden') return false;
      return r.left < f.right && r.right > f.left && r.top < f.bottom && r.bottom > f.top;
    })
    .map((e) => (e.getAttribute('aria-label') || e.textContent || e.tagName).trim().slice(0, 30));
}"""


def _under(seeded: Seeded, cases: list[tuple[str, int]]) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for path, width in cases:
            page = browser.new_context(
                viewport={"width": width, "height": 640 if width == 320 else 844}, has_touch=True
            ).new_page()
            page.goto(f"{seeded.base_url}{path}")
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(300)
            out[f"{path} {width}"] = page.evaluate(UNDER_FAB)
            page.close()
        browser.close()
    return out


async def test_at_rest_the_plus_button_covers_nothing_on_a_phone(seeded: Seeded) -> None:  # noqa: F811
    long = "PLA-1260 Fix pagination on the settlement export so the last page is not lost"
    for i in range(14):
        await seeded.svc.add_item(title=f"Inbox thought {i}", is_task=True)
        await seeded.svc.add_item(
            title=f"{long} {i}",
            is_task=True,
            project_id=None,
            due_at=datetime.now(UTC) - timedelta(days=20),
        )
    proj = await seeded.svc.create_project("Phone project")
    for i in range(14):
        await seeded.svc.add_item(title=f"{long} {i}", is_task=True, project_id=proj.id)
    cases = [("/today", 390), ("/today", 320), ("/inbox", 390), (f"/projects/{proj.id}", 390)]
    out = await asyncio.to_thread(_in_browser_thread, lambda: _under(seeded, cases))
    covered = {key: got for key, got in out.items() if got}
    assert not covered, str(covered)
