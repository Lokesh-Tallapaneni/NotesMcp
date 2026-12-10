# ruff: noqa: E501
"""Links, summaries and radios that stand alone (not inside a sentence) take a tap 12 px from their centre."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# A link inside running text (a sentence, rendered markdown, a table cell's prose) is exempt, as in WCAG 2.5.8.
SMALL = """() => [...document.querySelectorAll('a[href], summary, input[type=radio]')]
  .filter((e) => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden')
  .filter((e) => !e.closest('p, .md, .meta-line, dialog:not([open]), [hidden], [inert], .side, .tabbar'))
  .filter((e) => {
    e.scrollIntoView({ block: 'center', inline: 'center' });
    const b = e.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
    const hits = (px, py) => { const t = document.elementFromPoint(px, py); const near = t && t.closest('a[href]'); return t && (t === e || e.contains(t) || (e.href && near && near.href === e.href) || (e.labels && [...e.labels].some((l) => l.contains(t)))); };
    if (b.width >= 23.5 && b.height >= 23.5) return false;
    if (y < 12 || y > innerHeight - 12) return false;
    const miss = [[x, y - 11.5], [x, y + 11.5], [x - 11.5, y], [x + 11.5, y]].filter(([px, py]) => !hits(px, py));
    e.__miss = miss.map(([px, py]) => { const t = document.elementFromPoint(px, py); return t ? t.tagName + '.' + String(t.className).split(' ')[0] : 'none'; }).join(',');
    return miss.length > 0;
  })
  .map((e) => {
    const b = e.getBoundingClientRect();
    const p = e.parentElement; return `${p.tagName.toLowerCase()}.${String(p.className).split(' ')[0]}>${e.tagName.toLowerCase()}.${String(e.className).split(' ').join('.')} "${e.textContent.trim().slice(0, 24)}" ${Math.round(b.width)}x${Math.round(b.height)} [${e.__miss}]`;
  })"""


def _sweep(seeded: Seeded, project: str) -> dict[str, list[str]]:  # noqa: F811
    found: dict[str, list[str]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for width in (1280, 390):
            page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
            for path in (
                "/today",
                f"/item/{seeded.note_id}",
                f"/projects/{project}",
                "/activity",
                "/settings/security",
            ):
                page.goto(f"{seeded.base_url}{path}")
                page.wait_for_load_state("networkidle")
                small = page.evaluate(SMALL)
                if small:
                    found[f"{path} @{width}"] = small
            page.close()
        browser.close()
    return found


async def test_standalone_links_summaries_and_radios_are_24px(seeded: Seeded) -> None:  # noqa: F811
    project = await seeded.svc.create_project("Launch")
    await seeded.svc.set_project(seeded.note_id, project.id)
    found: Any = await asyncio.to_thread(
        _in_browser_thread, lambda: _sweep(seeded, str(project.id))
    )
    kinds = sorted(
        {
            " ".join((x.split(' "')[0], x.rsplit(" ", 1)[1], k.split(" ")[1]))
            for k, v in found.items()
            for x in v
        }
    )
    assert kinds == [], "\n".join(kinds)
