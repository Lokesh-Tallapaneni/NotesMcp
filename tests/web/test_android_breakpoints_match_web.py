"""Android switches layout at the web's widths: a rail from 600, the full sidebar from 1200.

The web's widths are ``NM.BREAKPOINTS`` in ds.js; Android's are ``Breakpoints`` in AppDimens.kt.
The rail's width differs on purpose: Android's rail prints each label under its icon (a touch
screen has no hover tip), so it is 80 dp against the web's 72 px icon rail.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DS_JS = (ROOT / "src/notesmcp/web/static/ds.js").read_text(encoding="utf-8")
DIMENS = (
    ROOT / "android/app/src/main/kotlin/app/notesmcp/android/ui/designsystem/tokens/AppDimens.kt"
).read_text(encoding="utf-8")


def _web() -> dict[str, int]:
    match = re.search(r"NM\.BREAKPOINTS\s*=\s*\{([^}]*)\}", DS_JS)
    assert match, "NM.BREAKPOINTS not found in ds.js"
    return {k: int(v) for k, v in re.findall(r"(\w+):\s*(\d+)", match.group(1))}


def _android() -> dict[str, int]:
    match = re.search(r"object Breakpoints \{([^}]*)\}", DIMENS)
    assert match, "object Breakpoints not found in AppDimens.kt"
    return {k: int(v) for k, v in re.findall(r"const val (\w+) = (\d+)", match.group(1))}


def test_the_rail_and_the_sidebar_start_at_the_same_widths() -> None:
    web, android = _web(), _android()
    assert android["MEDIUM"] == web["rail"]
    assert android["WIDE"] == web["wide"]


def test_android_has_no_layout_width_the_web_does_not() -> None:
    widths = {v for k, v in _android().items() if k != "SHORT_HEIGHT"}
    assert widths <= set(_web().values())
