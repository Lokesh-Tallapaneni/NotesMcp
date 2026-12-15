"""C30: every "Connect a source" link opens the same wizard, /settings/connect."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
_LINK = re.compile(
    r"<a\b[^>]*href=\\?[\"']([^\"'\\]+)\\?[\"'][^>]*>\s*Connect a source", re.IGNORECASE
)


def _links() -> list[tuple[str, str]]:
    files = [*WEB.glob("static/*.js"), *WEB.glob("templates/**/*.html")]
    return [
        (f.name, m.group(1)) for f in files for m in _LINK.finditer(f.read_text(encoding="utf-8"))
    ]


def test_there_are_connect_links_to_check() -> None:
    assert len(_links()) >= 3


def test_every_connect_a_source_link_opens_the_wizard() -> None:
    wrong = [(name, href) for name, href in _links() if href != "/settings/connect"]
    assert wrong == []
