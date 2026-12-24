"""Hover, selection and the J/K cursor are visible: at least 1.3:1 against what they sit on."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect  # noqa: E402

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_records_ui import World, world  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

# Contrast between the background painted under ``el`` and the one under ``ground``.
TINT = """([el, ground]) => {
  const solid = (e) => {
    for (; e; e = e.parentElement) {
      const c = getComputedStyle(e).backgroundColor;
      if (c !== "rgba(0, 0, 0, 0)" && c !== "transparent") return c;
    }
    return "rgb(255, 255, 255)";
  };
  const lum = (c) => {
    const ch = c.match(/[\\d.]+/g).slice(0, 3).map((v) => {
      v = c.startsWith("color(") ? Number(v) : Number(v) / 255;  // color-mix() gives color(srgb …)
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
  };
  const a = lum(solid(document.querySelector(el))), b = lum(solid(document.querySelector(ground)));
  return Math.round(((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)) * 100) / 100;
}"""


def _settings(server: Server) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server, "signin")
        expect(page.locator("#access-form .kind-card").first).to_be_visible()
        # The chosen tab's tint is the sliding ink (NM.ink, vertical strip), not the tab itself.
        ink = "[role=tablist] .tab-ink-v"
        expect(page.locator(ink)).to_have_count(1)
        page.wait_for_timeout(300)  # the ink settles on the chosen tab
        out["tab_selected"] = page.evaluate(TINT, [ink, ".settings-layout"])
        out["ink_on_tab"] = page.evaluate(
            """([ink, tab]) => {
              const a = document.querySelector(ink).getBoundingClientRect();
              const b = document.querySelector(tab).getBoundingClientRect();
              return Math.abs(a.top - b.top) < 2 && Math.abs(a.height - b.height) < 2;
            }""",
            [ink, "#tab-signin"],
        )
        page.locator("#tab-keys").hover()
        page.wait_for_timeout(300)
        out["tab_hover"] = page.evaluate(TINT, ["#tab-keys", ".settings-layout"])
        page.mouse.move(0, 0)
        out["card_checked"] = page.evaluate(
            TINT, ["#access-form .kind-card:has(input:checked)", "#access-form"]
        )
        checked = page.locator("#access-form .kind-card:has(input:checked)")
        out["card_border"] = checked.evaluate("e => getComputedStyle(e).borderTopColor")
        page.locator("#access-form .kind-card:not(:has(input:checked))").first.hover()
        page.wait_for_timeout(300)
        out["card_hover"] = page.evaluate(
            TINT, ["#access-form .kind-card:not(:has(input:checked)):hover", "#access-form"]
        )
        out["accent"] = page.evaluate(
            """() => {
              const p = document.createElement("i");
              p.style.color = "var(--accent)";
              document.body.append(p);
              const c = getComputedStyle(p).color;
              p.remove();
              return c;
            }"""
        )
        browser.close()
    return out


async def test_settings_tabs_and_choice_cards_show_hover_and_choice(unlocked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _settings(unlocked))
    assert out["tab_selected"] >= 1.3 and out["tab_hover"] >= 1.3, out
    assert out["ink_on_tab"], out
    assert out["card_checked"] >= 1.3 and out["card_hover"] >= 1.3, out
    assert out["card_border"] == out["accent"], out


def _today_cursor(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        expect(page.locator("#main .row").first).to_be_visible()
        page.locator("body").press("j")
        cursor = page.locator("#main .row.kb-cursor")
        expect(cursor).to_have_count(1)
        page.wait_for_timeout(300)  # the tint eases in
        out = {
            "tint": page.evaluate(TINT, ["#main .row.kb-cursor", "#main"]),
            "bar": cursor.evaluate("e => getComputedStyle(e).boxShadow"),
        }
        page.locator("body").press("j")
        out["moved"] = page.locator("#main .row.kb-cursor").count()
        browser.close()
        return out


async def test_today_shows_the_j_k_cursor_row(seeded: Seeded) -> None:  # noqa: F811
    from datetime import UTC, datetime, timedelta

    for index in range(3):
        await seeded.svc.add_item(
            title=f"Due {index}", is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _today_cursor(seeded))
    assert out["tint"] >= 1.3 and "inset" in out["bar"], out
    assert out["moved"] == 1, out


def _high_contrast(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        viewport = {"width": 1280, "height": 900}
        page = browser.new_context(viewport=viewport, forced_colors="active").new_page()
        page.goto(f"{seeded.base_url}/today")
        expect(page.locator("#main .row").first).to_be_visible()
        page.locator("body").press("j")
        cursor = page.locator("#main .row.kb-cursor")
        expect(cursor).to_have_count(1)
        out = {"cursor": cursor.evaluate("e => getComputedStyle(e).outlineStyle")}
        page.goto(f"{seeded.base_url}/tasks")
        ink = page.locator(".tabs .tab-ink").first
        ink.wait_for(state="attached")
        out["ink"] = ink.evaluate(
            "e => [getComputedStyle(e).forcedColorAdjust, getComputedStyle(e).backgroundColor]"
        )
        browser.close()
        return out


async def test_high_contrast_keeps_the_cursor_row_and_the_selected_tab(seeded: Seeded) -> None:  # noqa: F811
    from datetime import UTC, datetime, timedelta

    for index in range(2):
        await seeded.svc.add_item(
            title=f"Due {index}", is_task=True, due_at=datetime.now(UTC) - timedelta(days=1)
        )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _high_contrast(seeded))
    assert out["cursor"] == "solid", out
    adjust, colour = out["ink"]
    assert adjust == "none" and colour not in ("rgba(0, 0, 0, 0)", "transparent"), out


def _records_rows(world: World) -> dict[str, Any]:  # noqa: F811
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{world.base_url}/records/{world.project}/Job")
        rows = page.locator("#records-body tbody tr")
        expect(rows.first).to_be_visible()
        rows.first.hover()
        page.wait_for_timeout(300)
        out: dict[str, Any] = {
            "hover": page.evaluate(TINT, ["#records-body tbody tr:hover td", "#records-body"])
        }
        page.mouse.move(0, 0)
        page.locator("body").press("j")
        expect(page.locator("#records-body tbody tr.kb-cursor")).to_have_count(1)
        out["cursor"] = page.evaluate(
            TINT, ["#records-body tbody tr.kb-cursor td", "#records-body"]
        )
        page.keyboard.press("Enter")
        page.wait_for_url("**/record/*")
        out["opened"] = page.url
        browser.close()
        return out


async def test_records_rows_show_hover_and_a_j_k_cursor_that_opens(world: World) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _records_rows(world))
    assert out["hover"] >= 1.3 and out["cursor"] >= 1.3, out


SKIP_CONTRAST = """() => {
  const lum = (c) => {
    const ch = c.match(/[\\d.]+/g).slice(0, 3).map((v) => {
      v = c.startsWith("color(") ? Number(v) : Number(v) / 255;  // color-mix() gives color(srgb …)
      return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
  };
  const s = getComputedStyle(document.activeElement);
  const a = lum(s.color), b = lum(s.backgroundColor);
  return [document.activeElement.textContent.trim(),
    Math.round(((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)) * 100) / 100];
}"""


def _skip_link(seeded: Seeded) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        for palette in ("graphite", "paper", "console"):
            for theme in ("light", "dark"):
                page.goto(f"{seeded.base_url}/today")
                page.evaluate(
                    "([p, t]) => { document.documentElement.dataset.palette = p;"
                    " document.documentElement.dataset.theme = t; }",
                    [palette, theme],
                )
                page.keyboard.press("Tab")
                out[f"{palette} {theme}"] = page.evaluate(SKIP_CONTRAST)
        browser.close()
    return out


async def test_the_skip_link_is_readable_when_focused(seeded: Seeded) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _skip_link(seeded))
    for name, (text, ratio) in out.items():
        assert text == "Skip to main content" and ratio >= 4.5, (name, text, ratio)
