"""Every page switches layout at three widths: 600, 840 and 1200 px.

Phone below 600, two panes from 840, the full sidebar from 1200; Android uses 600 and 1200 too
(test_android_breakpoints_match_web.py). CSS cannot read a custom property
in a media query, so the widths are numbers checked here; scripts ask through ``NM.below`` and
``NM.atLeast`` in ds.js.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
SOURCES = sorted([*WEB.glob("static/*.css"), *WEB.glob("templates/*.html")])
SCRIPTS = sorted(WEB.glob("static/*.js"))
ALLOWED = {
    "max-width": {"599.98px", "839.98px", "1199.98px"},
    "min-width": {"600px", "840px", "1200px"},
}
WIDTH = re.compile(r"(max-width|min-width)\s*:\s*([0-9.]+px)")
MEDIA = re.compile(r"@media[^{]*")


def _query_widths(path: Path) -> list[tuple[str, str]]:
    text = path.read_text(encoding="utf-8")
    return [w for m in MEDIA.finditer(text) for w in WIDTH.findall(m.group(0))]


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_media_queries_use_the_shared_widths(path: Path) -> None:
    odd = [f"{k}: {v}" for k, v in _query_widths(path) if v not in ALLOWED[k]]
    assert not odd, f"{path.name} switches at {odd}; use 600, 840 or 1200 (max: n - 0.02px)"


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_scripts_ask_for_a_width_through_the_shared_helper(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    literal = re.findall(r"matchMedia\([^)]*width", text)
    # A page width compared with a number is a breakpoint of its own (Notes once opened at 900).
    literal += re.findall(r"inner(?:Width|Height)\s*[<>]=?\s*\d", text)
    assert not literal, f"{path.name} reads a width itself; use NM.below or NM.atLeast"


def test_the_helper_names_the_three_widths() -> None:
    ds = (WEB / "static" / "ds.js").read_text(encoding="utf-8")
    assert "NM.BREAKPOINTS = { rail: 600, panes: 840, wide: 1200 }" in ds
