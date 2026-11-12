# ruff: noqa: E501
"""A UI-craft audit run against every main page in both themes: accessibility basics and contrast."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import (  # noqa: E402
    MOBILE_PAGES,
    Seeded,
    _contrast,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e

# Runs in the page: text-bearing elements with their resolved colours, and unnamed controls.
AUDIT_JS = """
() => {
  const rgba = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(',').map(x => parseFloat(x)); return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1}; };
  const bgOf = (el) => { for (let e = el; e; e = e.parentElement) { const c = rgba(getComputedStyle(e).backgroundColor);
    if (c && c.a > 0.9) return getComputedStyle(e).backgroundColor; } return getComputedStyle(document.body).backgroundColor; };
  const low = [], unnamed = [];
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) < 0.5) continue;
    const r = el.getBoundingClientRect(); if (r.width < 4 || r.height < 4 || r.right < 0 || r.bottom < 0 || r.left > innerWidth) continue;
    if (el.disabled) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1);
    if (own) low.push({tag: el.tagName, text: el.textContent.trim().slice(0, 40), fg: cs.color, bg: bgOf(el), size: parseFloat(cs.fontSize)});
    const interactive = ['BUTTON', 'A', 'INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName);
    if (interactive && el.type !== 'hidden') {
      const name = (el.getAttribute('aria-label') || el.textContent || el.getAttribute('title') || el.getAttribute('placeholder') ||
        (el.labels && el.labels.length ? 'label' : '') || el.getAttribute('aria-labelledby') || '').trim();
      if (!name) unnamed.push(el.outerHTML.slice(0, 90));
    }
  }
  return {low, unnamed, h1: document.querySelectorAll('h1').length, lang: document.documentElement.lang};
}
"""


def _audit(base: str) -> dict[str, dict[str, list[str]]]:
    problems: dict[str, dict[str, list[str]]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for scheme in ("light", "dark"):
            page = browser.new_context(
                viewport={"width": 1280, "height": 900}, color_scheme=scheme
            ).new_page()
            for path in MOBILE_PAGES:
                page.goto(f"{base}{path}")
                page.wait_for_timeout(600)
                result = page.evaluate(AUDIT_JS)
                found: dict[str, list[str]] = {"contrast": [], "unnamed": [], "structure": []}
                for node in result["low"]:
                    try:
                        ratio = _contrast(node["fg"], node["bg"])
                    except ValueError:
                        continue
                    need = 3.0 if node["size"] >= 24 else 4.5
                    if ratio < need:
                        found["contrast"].append(f'{node["tag"]} "{node["text"]}" {ratio:.1f}')
                found["unnamed"] = result["unnamed"][:5]
                if result["h1"] != 1:
                    found["structure"].append(f"{result['h1']} h1 elements")
                if not result["lang"]:
                    found["structure"].append("no lang attribute")
                if any(found.values()):
                    problems[f"{scheme} {path}"] = {k: v[:6] for k, v in found.items() if v}
        browser.close()
    return problems


async def test_every_main_page_passes_the_ui_craft_audit(seeded: Seeded) -> None:  # noqa: F811
    problems = await asyncio.to_thread(_in_browser_thread, lambda: _audit(seeded.base_url))
    assert problems == {}, problems


def _audit_page_html(html: str) -> dict[str, object]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_page()
        page.set_content(html)
        result = page.evaluate(AUDIT_JS)
        browser.close()
    return dict(result)


async def test_the_audit_itself_catches_low_contrast_and_unnamed_controls() -> None:
    bad = (
        '<html lang="en"><body style="background:#fff"><h1>x</h1>'
        '<p style="color:#bbb">faint grey text here</p><button></button></body></html>'
    )
    result = await asyncio.to_thread(_in_browser_thread, lambda: _audit_page_html(bad))
    faint = [n for n in result["low"] if "faint" in n["text"]]  # type: ignore[index, union-attr]
    assert faint and _contrast(faint[0]["fg"], faint[0]["bg"]) < 4.5
    assert result["unnamed"]


def _touch_targets(base: str) -> dict[str, list[str]]:
    small: dict[str, list[str]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(
            viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
        ).new_page()
        for path in ("/tasks", "/inbox", "/projects", "/tags"):
            page.goto(f"{base}{path}")
            page.wait_for_timeout(600)
            found = page.evaluate(
                """() => [...document.querySelectorAll('.btn, .field, .tab, input[type=checkbox]')]
                  .filter(e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
                    return r.width > 0 && cs.visibility !== 'hidden' && e.getClientRects().length; })
                  .filter(e => { const r = e.getBoundingClientRect();
                    return e.type === 'checkbox' ? (r.width < 24 || r.height < 24) : r.height < 43.5; })
                  .map(e => (e.className || e.type) + ' ' + Math.round(e.getBoundingClientRect().height))
                  .slice(0, 6)"""
            )
            if found:
                small[path] = found
        browser.close()
    return small


async def test_touch_targets_are_big_enough_on_a_phone(seeded: Seeded) -> None:  # noqa: F811
    small = await asyncio.to_thread(_in_browser_thread, lambda: _touch_targets(seeded.base_url))
    assert small == {}, small
