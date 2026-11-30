"""The design tokens in ds.css match the foundations board (colour, radii, motion, type)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CSS = (
    Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "ds.css"
).read_text(encoding="utf-8")


def _block(selector: str) -> dict[str, str]:
    start = CSS.index(selector)
    body = CSS[CSS.index("{", start) + 1 : CSS.index("}", start)]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", body))


LIGHT = _block(':root,\n:root[data-theme="light"]')
DARK = _block(':root[data-theme="dark"]')


@pytest.mark.parametrize(
    ("token", "value"),
    [
        ("--bg", "#f4f3ef"),
        ("--surface", "#fbfaf8"),
        ("--sidebar", "#eeede8"),
        ("--selected", "#e1ded6"),
        ("--ink", "#16140f"),
        ("--ink-2", "#56524a"),
        ("--ink-3", "#625e55"),
        ("--line-ctl", "#8c877e"),
        ("--line-strong", "#8f8a80"),
        ("--signal", "#a62b22"),
        ("--wait", "#7d540a"),
        ("--positive", "#356a40"),
        ("--agent", "#3c5a80"),
    ],
)
def test_light_colours_match_the_board(token: str, value: str) -> None:
    assert LIGHT[token] == value


@pytest.mark.parametrize(
    ("token", "value"),
    [
        ("--bg", "#141311"),
        ("--ink", "#ece8df"),
        ("--signal", "#f26b5d"),
        ("--wait", "#d6a447"),
        ("--positive", "#7fb08a"),
        ("--agent", "#8da8ce"),
    ],
)
def test_dark_colours_match_the_board(token: str, value: str) -> None:
    assert DARK[token] == value


def test_every_light_colour_has_a_dark_pair() -> None:
    colours = {k for k, v in LIGHT.items() if v.startswith("#") or v.startswith("rgba")}
    assert colours - set(DARK) == set()


def test_radii_and_motion_match_the_board() -> None:
    assert LIGHT["--r-ctl"] == "6px" and LIGHT["--r-panel"] == "10px"
    assert (LIGHT["--t-fast"], LIGHT["--t-base"], LIGHT["--t-slow"], LIGHT["--t-hold"]) == (
        "120ms",
        "180ms",
        "240ms",
        "600ms",
    )
    assert LIGHT["--ease"] == "cubic-bezier(0.2, 0.8, 0.2, 1)"


def test_reduced_motion_drops_movement_but_keeps_fades_and_colour() -> None:
    block = CSS[CSS.index("@media (prefers-reduced-motion: reduce)") :]
    block = block[: block.index("}\n}") + 3]
    assert "transition: none !important" not in block and "animation: none !important" not in block
    props = block[
        block.index("transition-property") : block.index(
            "!important", block.index("transition-property")
        )
    ]
    assert "opacity" in props and "background-color" in props and "transform" not in props


@pytest.mark.parametrize(
    ("selector", "size", "line"),
    [(".page-title {", "28px", "36px"), (".meta {", "12px", "16px"), ("h2.h2 {", "16px", "24px")],
)
def test_type_scale_matches_the_board(selector: str, size: str, line: str) -> None:
    body = CSS[CSS.index(selector) : CSS.index("}", CSS.index(selector))]
    token = {"28px": "--fs-title", "12px": "--fs-caption", "16px": "--fs-read"}[size]
    assert f"font-size: {size}" in body or f"font-size: var({token})" in body
    assert f"{token}: {size}" in CSS and f"line-height: {line}" in body


def test_body_text_is_13_over_20_in_the_ui_font() -> None:
    body = CSS[CSS.index("body.v3 {") : CSS.index("}", CSS.index("body.v3 {"))]
    assert "font: 400 13px/20px var(--font-ui)" in body


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize(("theme", "tokens"), [("light", LIGHT), ("dark", DARK)])
def test_waiting_chips_are_readable_in_both_themes(theme: str, tokens: dict[str, str]) -> None:
    assert "--wait-soft" in tokens, f"--wait-soft is missing from the {theme} theme"
    assert _contrast(tokens["--ink"], tokens["--wait-soft"]) >= 4.5


@pytest.mark.parametrize(("theme", "tokens"), [("light", LIGHT), ("dark", DARK)])
def test_every_soft_background_keeps_body_text_readable(theme: str, tokens: dict[str, str]) -> None:
    for name, value in tokens.items():
        if name.endswith("-soft") and value.startswith("#"):
            assert _contrast(tokens["--ink"], value) >= 4.5, f"{name} in {theme}"
