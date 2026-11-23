"""Markup rules the Lighthouse audit flagged: labelled bars need a role, pages need an icon."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
_BAR = re.compile(r'<div class="bar"[^>]*>')


def _bars() -> list[tuple[str, str]]:
    return [
        (js.name, tag)
        for js in (WEB / "static").glob("*.js")
        for tag in _BAR.findall(js.read_text("utf-8"))
    ]


def test_there_are_bars_to_check() -> None:
    assert len(_bars()) >= 4


@pytest.mark.parametrize(("name", "tag"), _bars())
def test_a_bar_is_either_labelled_as_an_image_or_hidden(name: str, tag: str) -> None:
    labelled = "aria-label" in tag
    assert ('role="img"' in tag) if labelled else ('aria-hidden="true"' in tag), (name, tag)


@pytest.mark.parametrize("template", ["base.html", "shell.html", "authbase.html"])
def test_every_page_head_declares_an_icon(template: str) -> None:
    head = (WEB / "templates" / template).read_text("utf-8").split("</head>")[0]
    assert '<link rel="icon"' in head
