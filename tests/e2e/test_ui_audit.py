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
AUDIT_JS = r"""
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


TYPE_JS = """
() => {
  const sizes = {}, families = {}, transforms = new Set(), spacing = new Set(), italic = [];
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.right < 0 || r.left > innerWidth) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 0);
    if (!own) continue;
    const size = Math.round(parseFloat(cs.fontSize) * 10) / 10;
    (sizes[size] = sizes[size] || []).push(el.tagName + ':' + el.textContent.trim().slice(0, 18));
    const fam = cs.fontFamily.split(',')[0].replace(/["']/g, '').trim();
    (families[fam] = families[fam] || []).push(el.tagName + ':' + el.textContent.trim().slice(0, 18));
    if (cs.textTransform !== 'none') transforms.add(el.tagName + ':' + cs.textTransform);
    if (cs.letterSpacing !== 'normal' && Math.abs(parseFloat(cs.letterSpacing)) > 0.6) spacing.add(el.tagName + ':' + cs.letterSpacing);
    if (cs.fontStyle === 'italic' && /^H[1-6]$/.test(el.tagName)) italic.push(el.tagName);
  }
  return { sizes, families, transforms: [...transforms], spacing: [...spacing], italic };
}
"""

ALLOWED_SIZES = {11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 20.0, 22.0, 24.0, 28.0, 32.0}
ALLOWED_FAMILIES = {"Inter", "JetBrains Mono", "ui-monospace", "Menlo", "Consolas"}


def _typography(base: str) -> dict[str, list[str]]:
    problems: dict[str, list[str]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        phone = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        desktop = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for path, page in [(p, pg) for p in MOBILE_PAGES for pg in (desktop, phone)]:
            page.goto(f"{base}{path}")
            page.wait_for_timeout(500)
            result = page.evaluate(TYPE_JS)
            found: list[str] = []
            for size, who in result["sizes"].items():
                if float(size) < 12.0 or float(size) not in ALLOWED_SIZES:
                    found.append(f"size {size}px: {who[:2]}")
            for family, who in result["families"].items():
                if family not in ALLOWED_FAMILIES:
                    found.append(f"font {family}: {who[:2]}")
            found += [f"transform {t}" for t in result["transforms"]]
            found += [f"letter-spacing {s}" for s in result["spacing"]]
            found += [f"italic {i}" for i in result["italic"]]
            if found:
                problems[f"{path} @{page.viewport_size['width']}"] = found[:8]  # type: ignore[index]
        browser.close()
    return problems


async def test_every_main_page_follows_the_typography_spec(seeded: Seeded) -> None:  # noqa: F811
    problems = await asyncio.to_thread(_in_browser_thread, lambda: _typography(seeded.base_url))
    assert problems == {}, problems
