"""B6: durations and curves in the v3 styles come from tokens, never from literals (design B06)."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
LITERAL_TIME = re.compile(r"(?<![\w.-])\d*\.?\d+m?s\b")
FILES = [WEB / "static" / "ds.css", *sorted((WEB / "templates").glob("*.html"))]
# base.html and app.css are the retired legacy shell, removed in B10.
LEGACY = {"base.html"}


def _motion_declarations(text: str) -> list[str]:
    root_end = text.find("}", text.find(":root")) if ":root" in text else 0
    body = text[root_end:]
    return [
        m.group(0)
        for m in re.finditer(
            r"(?:transition|animation)(?:-duration|-timing-function)?\s*:[^;}]*", body
        )
    ]


def test_no_literal_durations_or_curves_in_motion_declarations() -> None:
    offenders = []
    for path in FILES:
        if path.name in LEGACY:
            continue
        for declaration in _motion_declarations(path.read_text(encoding="utf-8")):
            if "cubic-bezier(" in declaration or LITERAL_TIME.search(declaration):
                offenders.append(f"{path.name}: {declaration.strip()}")
    assert offenders == []


def test_the_motion_tokens_exist() -> None:
    css = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
    for token in (
        "--t-fast",
        "--t-base",
        "--t-slow",
        "--t-loop",
        "--ease",
        "--ease-out",
        "--ease-sheet",
    ):
        assert f"{token}:" in css
