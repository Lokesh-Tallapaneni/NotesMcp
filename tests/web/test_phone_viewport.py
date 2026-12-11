"""Phone layouts use the visible viewport and clear the browser bars and home strip (RSP-1, 2)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
CSS = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
SHEETS = {"ds.css": CSS} | {
    p.name: p.read_text(encoding="utf-8") for p in (WEB / "templates").glob("*.html")
}


@pytest.mark.parametrize("template", ["shell.html", "authbase.html"])
def test_the_page_extends_under_the_home_indicator(template: str) -> None:
    head = (WEB / "templates" / template).read_text(encoding="utf-8")
    viewport = re.search(r'<meta name="viewport" content="([^"]+)"', head)
    assert viewport is not None and "viewport-fit=cover" in viewport.group(1), template


def test_every_full_height_has_a_dynamic_viewport_line() -> None:
    # 100vh on a phone includes the area behind the browser bars; each is followed by its dvh form.
    missing = []
    for name, text in SHEETS.items():
        for m in re.finditer(r"([\w-]+)\s*:\s*([^;{}]*\b100vh\b[^;{}]*);", text):
            prop, value = m.group(1), m.group(2)
            after = text[m.end() : m.end() + 200]
            if f"{prop}: {value.replace('100vh', '100dvh')}".replace(" ", "") not in after.replace(
                " ", ""
            ):
                missing.append(f"{name}: {prop}: {value}")
    assert not missing, missing


def test_bottom_bars_sit_above_the_tab_bar_and_the_home_indicator() -> None:
    # One token says how much the bottom chrome covers; nothing hard-codes the tab bar's 56 px.
    assert "--bottom-chrome: calc(var(--tabbar-h) + env(safe-area-inset-bottom))" in CSS
    literal = []
    for name, text in SHEETS.items():
        literal += [
            f"{name}: {m.group(0)}"
            for m in re.finditer(r"(bottom|inset)\s*:[^;{}]*\b(56|72)px[^;{}]*", text)
        ]
    assert not literal, literal
    tabbar = re.search(r"\n  \.tabbar \{([^}]*)\}", CSS)
    assert tabbar is not None and "height: var(--bottom-chrome)" in tabbar.group(1)
