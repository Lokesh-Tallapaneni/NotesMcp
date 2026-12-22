"""B6: durations and curves in the v3 styles come from tokens, never from literals (design B06)."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
LITERAL_TIME = re.compile(r"(?<![\w.-])\d*\.?\d+m?s\b")
FILES = [WEB / "static" / "ds.css", *sorted((WEB / "templates").glob("*.html"))]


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
        "--ease-sheet",
    ):
        assert f"{token}:" in css


ROOT = WEB.parents[2]
MOTION_KT = (
    ROOT
    / "android"
    / "app"
    / "src"
    / "main"
    / "kotlin"
    / "app"
    / "notesmcp"
    / "android"
    / "ui"
    / "designsystem"
    / "tokens"
    / "Motion.kt"
)


def _css_ms(token: str) -> int:
    css = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
    match = re.search(rf"{token}:\s*(\d+)ms;", css)
    assert match, token
    return int(match.group(1))


def _kotlin_const(name: str) -> int:
    match = re.search(rf"const val {name} = (\d+)", MOTION_KT.read_text(encoding="utf-8"))
    assert match, name
    return int(match.group(1))


def test_web_js_and_android_share_one_set_of_durations_and_one_curve() -> None:
    """A JS timer that removes a node before its CSS fade ends cuts the fade off."""
    ds_js = (WEB / "static" / "ds.js").read_text(encoding="utf-8")
    steps_js = (WEB / "static" / "liststeps.js").read_text(encoding="utf-8")
    toast_exit = int(re.search(r"TOAST_TIMING = \{[^}]*exit: (\d+)", ds_js).group(1))
    row_exit = int(re.search(r"NM\.ROW_EXIT_MS = (\d+);", steps_js).group(1))
    assert toast_exit == row_exit == _css_ms("--t-fast") == _kotlin_const("FAST")
    assert _css_ms("--t-base") == _kotlin_const("BASE")
    assert _css_ms("--t-slow") == _kotlin_const("SLOW")
    assert _css_ms("--t-loop") == _kotlin_const("SHIMMER_LOOP")
    css = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
    web_curve = re.search(r"--ease: cubic-bezier\(([^)]*)\);", css).group(1).replace(" ", "")
    kotlin = MOTION_KT.read_text(encoding="utf-8")
    kt_curve = re.search(r"CubicBezierEasing\(([^)]*)\)", kotlin).group(1)
    assert web_curve == kt_curve.replace("f", "").replace(" ", "")
