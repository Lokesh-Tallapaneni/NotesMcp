"""One "dim the list while the server answers" and one debounce, in liststeps.js (S4-11).

Six pages toggled ``is-searching`` and ``aria-busy`` by hand, and the board forgot ``aria-busy``
altogether, so a screen reader was never told it was busy; debouncing was written six ways.
"""

from __future__ import annotations

import re
from pathlib import Path

import notesmcp

STATIC = Path(notesmcp.__file__).parent / "web" / "static"
# Busy, but not a list dimmed while the server answers: a comment thread's load (a dim would
# flash on every live update) and a form while it submits. ds.js has NM.withBusy, a button's
# delayed busy mark.
OTHER_BUSY = {"comments.js", "quickadd.js"}


def _pages() -> list[Path]:
    return [f for f in sorted(STATIC.glob("*.js")) if f.name not in {"liststeps.js", "ds.js"}]


def test_only_ds_js_dims_a_list_while_the_server_answers() -> None:
    offenders = [
        f"{f.name}:{n}"
        for f in _pages()
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if "is-searching" in line
        or (f.name not in OTHER_BUSY and re.search(r"aria-busy\"?,", line))
    ]
    assert offenders == []


def test_no_page_writes_its_own_typing_pause() -> None:
    pause = re.compile(r"function debounce\b|\w*PAUSE_MS\s*=")
    offenders = [
        f"{f.name}:{n}"
        for f in _pages()
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if pause.search(line)
    ]
    assert offenders == []
