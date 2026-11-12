"""Motion stays short and every animated surface has a reduced-motion rule."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
FILES = [*(WEB / "static").glob("ds.css"), *(WEB / "templates").glob("*.html")]
DECLARATION = re.compile(r"(?:animation|transition)\s*:[^;}]*")
TIME = re.compile(r"(\d+(?:\.\d+)?)(ms|s)")
# Loops (skeleton shimmer, spinners) are allowed to be long; they are not interactions.
MAX_MS = 400


def _durations(text: str) -> list[tuple[float, str]]:
    found: list[tuple[float, str]] = []
    for match in DECLARATION.finditer(text):
        declaration = match.group(0)
        if "infinite" in declaration:
            continue
        times = [float(n) * (1000 if unit == "s" else 1) for n, unit in TIME.findall(declaration)]
        if times:
            found.append((max(times), " ".join(declaration.split())))
    return found


def test_no_interaction_animation_is_longer_than_400ms() -> None:
    too_long = [
        (f.name, text)
        for f in FILES
        for ms, text in _durations(f.read_text(encoding="utf-8"))
        if ms > MAX_MS
    ]
    assert too_long == []


def test_the_design_stylesheet_has_a_reduced_motion_rule() -> None:
    css = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in css


def test_templates_that_animate_also_handle_reduced_motion() -> None:
    offenders = []
    for template in (WEB / "templates").glob("*.html"):
        text = template.read_text(encoding="utf-8")
        animates = re.search(r"animation\s*:\s*[a-z-]+\s+\d", text) is not None
        if animates and "prefers-reduced-motion" not in text:
            offenders.append(template.name)
    assert offenders == []


def test_the_motion_scanner_would_catch_a_slow_animation() -> None:
    assert _durations(".x{animation:fade 900ms ease}") == [(900.0, "animation:fade 900ms ease")]
    assert _durations(".x{animation:spin 2s linear infinite}") == []
