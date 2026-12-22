"""Markup rules the Lighthouse audit flagged: labelled bars need a role, pages need an icon."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
_BAR = re.compile(r'<div class="bar(?: s-[0-9a-f]{7})?"[^>]*>')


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


@pytest.mark.parametrize("template", ["shell.html", "authbase.html"])
def test_every_page_head_declares_an_icon(template: str) -> None:
    head = (WEB / "templates" / template).read_text("utf-8").split("</head>")[0]
    # The NotesMCP mark in the browser tab (an empty ``data:,`` left the tab blank).
    assert '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">' in head
    svg = (WEB / "static" / "favicon.svg").read_text("utf-8")
    assert svg.startswith("<svg") and "<path" in svg


def test_the_saved_view_delete_button_is_not_a_child_of_the_tablist_for_assistive_tech() -> None:
    js = (WEB / "static" / "tasks.js").read_text("utf-8")
    button = re.search(r"<button[^>]*data-view-del[^>]*>", js)
    assert button is not None
    assert 'aria-hidden="true"' in button.group(0)
    assert 'tabindex="-1"' in button.group(0)
    # The 28 px minimum width is a class now: the button carries it and the stylesheet defines it.
    cls = re.search(r"class=\"[^\"]*(s-[0-9a-f]{7})", button.group(0))
    assert cls
    css = (WEB / "static" / "ds.css").read_text("utf-8")
    assert "min-width: 28px" in css[css.index(f".{cls.group(1)} {{") :][:120]
    assert 'e.key === "Delete"' in js
