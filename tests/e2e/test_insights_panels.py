# ruff: noqa: E501, F811
"""Insights panels show their whole story: no hidden inner scroll, a legend for colour, readable shading."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_layout_shift import OBSERVER  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _seed_projects(seeded: Seeded, count: int) -> None:
    for p in range(count):
        project = await seeded.svc.create_project(f"Insight {p:02d}")
        for i in range(p % 4 + 1):
            await seeded.svc.add_item(title=f"Open {p}-{i}", is_task=True, project_id=project.id)
        await seeded.svc.add_item(
            title=f"Late {p}",
            is_task=True,
            project_id=project.id,
            due_at=datetime.now(UTC) - timedelta(days=2),
        )


def _open_work(seeded: Seeded, width: int) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
        page.add_init_script("(" + OBSERVER + ")()")
        page.goto(f"{seeded.base_url}/insights")
        expect(page.locator("#pivot tbody tr").first).to_be_visible()
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(800)
        box = page.locator("#pivot")
        out: dict[str, Any] = {
            # The reserved height still holds a full table, so nothing below jumps while it loads.
            "cls": round(page.evaluate("window.__cls"), 3),
            "inner_scroll": box.evaluate("(el) => el.scrollHeight - el.clientHeight"),
            "foot_in_box": box.evaluate(
                "(el) => { const f = el.querySelector('tfoot'); return !!f && f.getBoundingClientRect().bottom <= el.getBoundingClientRect().bottom + 1; }"
            ),
            "rows": page.locator("#pivot tbody tr").count(),
            "more": page.locator("#pivot-more").inner_text(),
        }
        page.locator("#pivot-more").click()
        out["rows_after"] = page.locator("#pivot tbody tr").count()
        out["more_after"] = page.locator("#pivot-more").count()
        out["inner_scroll_after"] = box.evaluate("(el) => el.scrollHeight - el.clientHeight")
        out["focus"] = page.evaluate(
            "document.activeElement && document.activeElement.closest('#pivot') !== null"
        )
        browser.close()
    return out


@pytest.mark.parametrize("width", [1280, 390])
async def test_open_work_shows_its_totals_and_expands_in_place(seeded: Seeded, width: int) -> None:
    await _seed_projects(seeded, 14)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _open_work(seeded, width))
    assert out["inner_scroll"] <= 0 and out["foot_in_box"] and out["cls"] < 0.1, out
    # The seeded workspace has its own open tasks too, so count from what the expanded table shows.
    assert out["rows_after"] >= 14 and out["more_after"] == 0, out
    assert out["more"] == f"Show {out['rows_after'] - out['rows']} more", out
    assert out["inner_scroll_after"] <= 0 and out["focus"], out


def _workload(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/insights")
        expect(page.locator("#load .bar").first).to_be_visible()
        out = {
            "bars": page.locator("#load .bar").evaluate_all(
                "(bs) => bs.map((b) => b.getAttribute('aria-label'))"
            ),
            "segments": page.locator("#load .bar-fill i").evaluate_all(
                "(is) => [...new Set(is.map((i) => getComputedStyle(i).backgroundColor))]"
            ),
            "legend": page.locator("#load-sec .legend > span").evaluate_all(
                "(ss) => ss.map((s) => [s.textContent.trim(), getComputedStyle(s.querySelector('.sw')).backgroundColor])"
            ),
        }
        browser.close()
    return out


async def test_workload_colours_are_named_in_a_legend(seeded: Seeded) -> None:
    await _seed_projects(seeded, 3)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _workload(seeded))
    totals = {"overdue": 0, "waiting": 0, "ready": 0}
    for label in out["bars"]:
        for part in label.split(", "):
            n, word = part.split(" ")
            totals[word] += int(n)
    names = [text for text, _ in out["legend"]]
    assert names == [
        f"Overdue {totals['overdue']}",
        f"Waiting {totals['waiting']}",
        f"Ready {totals['ready']}",
    ], out
    assert set(out["segments"]) <= {colour for _, colour in out["legend"]}, out


# Per shaded cell of a column: its tint's alpha and its figure's contrast over the tint on the panel.
_SHADES = """(col) => {
  const nums = (c) => c.match(/[\\d.]+/g).map(Number);
  const rgb = (c) => { const n = nums(c); return c.startsWith('color(') ? n.slice(0, 3).map((x) => x * 255).concat(n[3] ?? 1) : n.slice(0, 3).concat(n[3] ?? 1); };
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  const panel = rgb(getComputedStyle(document.querySelector('#open-sec')).backgroundColor);
  return [...document.querySelectorAll(`#pivot tbody td:nth-child(${col}) span[style]`)].map((s) => {
    const t = rgb(getComputedStyle(s).backgroundColor), a = t[3];
    const bg = [0, 1, 2].map((i) => t[i] * a + panel[i] * (1 - a)), fg = rgb(getComputedStyle(s).color);
    const [hi, lo] = [lum(fg), lum(bg)].sort((x, y) => y - x);
    return { n: Number(s.textContent), alpha: a, contrast: (hi + 0.05) / (lo + 0.05) };
  });
}"""


def _heat(seeded: Seeded, scheme: str) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": 1280, "height": 900}, color_scheme=scheme)
        page = context.new_page()
        page.goto(f"{seeded.base_url}/insights")
        expect(page.locator("#pivot tbody tr").first).to_be_visible()
        if page.locator("#pivot-more").count():
            page.locator("#pivot-more").click()
        # Columns: name, Overdue, Waiting, Ready, Total.
        out = {"overdue": page.evaluate(_SHADES, 2), "ready": page.evaluate(_SHADES, 4)}
        browser.close()
    return out


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_heat_shading_tells_small_from_large_in_each_column(
    seeded: Seeded, scheme: str
) -> None:
    for p in range(1, 7):
        project = await seeded.svc.create_project(f"Heat {p}")
        for i in range(p):
            await seeded.svc.add_item(
                title=f"Late {p}-{i}",
                is_task=True,
                project_id=project.id,
                due_at=datetime.now(UTC) - timedelta(days=2),
            )
    busy = await seeded.svc.create_project("Heat busy")
    for i in range(30):
        await seeded.svc.add_item(title=f"Ready {i}", is_task=True, project_id=busy.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _heat(seeded, scheme))
    for column, cells in out.items():
        by_n = sorted(cells, key=lambda c: c["n"])
        assert by_n[-1]["alpha"] - by_n[0]["alpha"] >= 0.2, (column, by_n)
        assert all(c["contrast"] >= 4.5 for c in cells), (column, cells)


def _who(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        feed: list[str] = []
        page.on("request", lambda r: feed.append(r.url) if "/api/v1/changes" in r.url else None)
        page.goto(f"{seeded.base_url}/insights")
        expect(page.locator("#who .num").first).to_be_visible()
        page.wait_for_load_state("networkidle")
        out = {"agents": page.locator('#who [data-who="agents"]').inner_text(), "feed": feed}
        browser.close()
        return out


async def test_who_changed_things_counts_the_whole_week_on_the_server(seeded: Seeded) -> None:
    for _ in range(205):
        await seeded.svc.cache.record_item_change(
            item_id="i1",
            op="update_item",
            actor_prefix="k1",
            actor_label="agent",
            request_id=None,
            by_agent=True,
            diff={"title": ["a", "b"]},
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _who(seeded))
    assert out["agents"] == "205" and out["feed"] == [], out
