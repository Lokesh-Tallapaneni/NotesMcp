"""Popup menus are built once, in pickers.js (S4-10).

Seven menus repeated the same scaffolding (class, role, menu-item buttons, placement), so a
keyboard, focus or placement fix had to land seven times; the assignee picker placed itself and
missed the flip above its button and the bottom-bar avoidance every other popover gets.
"""

from __future__ import annotations

from pathlib import Path

import notesmcp

STATIC = Path(notesmcp.__file__).parent / "web" / "static"


def test_only_pickers_js_builds_a_menu() -> None:
    offenders = [
        f"{f.name}:{n}"
        for f in sorted(STATIC.glob("*.js"))
        if f.name != "pickers.js"
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if 'setAttribute("role", "menu")' in line
    ]
    assert offenders == []


def test_the_assignee_picker_is_placed_like_every_other_popover() -> None:
    js = (STATIC / "item.js").read_text(encoding="utf-8")
    assert "NM.popover(pick.box" in js
    assert "pick.box.style.top" not in js
