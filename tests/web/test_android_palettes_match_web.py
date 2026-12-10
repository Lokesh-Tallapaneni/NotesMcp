"""Android draws the same three palettes as the web: every colour role, in light and dark.

The web's values live in ``ds.css``; Android's in ``AppColors.kt`` as one ``AppColors(...)`` per
palette and mode. A colour changed on one side fails here until the other side follows.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "src" / "notesmcp" / "web" / "static" / "ds.css").read_text(encoding="utf-8")
KOTLIN = (
    ROOT / "android/app/src/main/kotlin/app/notesmcp/android/ui/designsystem/tokens/AppColors.kt"
).read_text(encoding="utf-8")

# (Kotlin value, the ds.css block that holds the same palette and mode)
PALETTES = [
    ("GraphiteLight", ':root[data-theme="light"]'),
    ("GraphiteDark", ':root[data-theme="dark"]'),
    ("PaperLight", ':root[data-palette="paper"]:not([data-theme="dark"])'),
    ("PaperDark", ':root[data-palette="paper"][data-theme="dark"]'),
    ("ConsoleLight", ':root[data-palette="console"]:not([data-theme="dark"])'),
    ("ConsoleDark", ':root[data-palette="console"][data-theme="dark"]'),
]


def _css_block(selector: str) -> dict[str, tuple[int, int, int, int]]:
    """``--name`` → (r, g, b, alpha 0-255) for the hex and rgba colours declared in one block."""
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match, f"no ds.css block {selector}"
    out: dict[str, tuple[int, int, int, int]] = {}
    for name, value in re.findall(r"--([a-z0-9-]+):\s*([^;]+);", match.group(1)):
        value = value.strip()
        if re.fullmatch(r"#[0-9a-f]{6}", value):
            out[name] = (int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16), 255)
        elif rgba := re.fullmatch(r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", value):
            r, g, b, a = rgba.groups()
            out[name] = (int(r), int(g), int(b), round(float(a) * 255))
    return out


def _kotlin_palette(name: str) -> dict[str, tuple[int, int, int, int]]:
    """CSS-style name (``ink-2``, ``agent-bg``) → colour for one ``AppColors(...)`` value."""
    match = re.search(rf"val {name} = AppColors\((.*?)\n\)", KOTLIN, re.S)
    assert match, f"no AppColors value {name} in AppColors.kt"
    out: dict[str, tuple[int, int, int, int]] = {}
    for field, argb in re.findall(r"(\w+) = Color\(0x([0-9A-Fa-f]{8})\)", match.group(1)):
        css = re.sub(r"(?<=[a-z])([A-Z0-9])", r"-\1", field).lower()
        a, r, g, b = (int(argb[i : i + 2], 16) for i in range(0, 8, 2))
        out[css] = (r, g, b, a)
    return out


@pytest.mark.parametrize(("kotlin", "selector"), PALETTES, ids=[p[0] for p in PALETTES])
def test_every_android_colour_role_equals_the_web(kotlin: str, selector: str) -> None:
    android = _kotlin_palette(kotlin)
    web = _css_block(selector)
    assert {"bg", "ink", "accent", "on-accent", "hover", "selected"} <= android.keys()
    differ = {
        role: (f"android {colour}", f"web {web.get(role)}")
        for role, colour in android.items()
        # rgba alphas are rounded on both sides, so one step apart is the same colour.
        if role not in web or colour[:3] != web[role][:3] or abs(colour[3] - web[role][3]) > 1
    }
    assert not differ, differ


def test_the_kebab_names_read_the_way_ds_css_writes_them() -> None:
    sample = "val X = AppColors(\n    ink2 = Color(0xFF000000),\n    agentBg = Color(0xFF000001)\n)"
    found = re.search(r"val X = AppColors\((.*?)\n\)", sample, re.S)
    assert found
    names = [
        re.sub(r"(?<=[a-z])([A-Z0-9])", r"-\1", f).lower()
        for f, _ in re.findall(r"(\w+) = Color\(0x([0-9A-Fa-f]{8})\)", found.group(1))
    ]
    assert names == ["ink-2", "agent-bg"]
