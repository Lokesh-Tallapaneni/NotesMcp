"""The shared body editor reports its errors through NM.reportError, not a page's own element.

It runs on the Notes page and the item page; ``#note-err`` exists only on the first, so a failed
``[[`` create on the item page threw before the picker closed (UI-012).
"""

from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"


def test_the_body_editor_names_no_page_specific_element() -> None:
    source = (STATIC / "bodyeditor.js").read_text(encoding="utf-8")
    assert "note-err" not in source
    assert "NM.reportError(" in source
