"""Page layout lives in ds.css on the shared widths, never in a page's own style block (C11)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
PAGE_OF = {
    "tasks.html": "tasks",
    "itempage.html": "item",
    "notespage.html": "notes",
    "upcomingpage.html": "upcoming",
    "insights.html": "insights",
    "settingspage.html": "settings",
}
MOVED = tuple(PAGE_OF)


def test_no_template_carries_a_style_block() -> None:
    styled = [
        p.name for p in (WEB / "templates").rglob("*.html") if "<style" in p.read_text("utf-8")
    ]
    assert styled == [], "put page rules in ds.css under body[data-page=...]"


@pytest.mark.parametrize("name", MOVED)
def test_these_pages_carry_no_style_block_of_their_own(name: str) -> None:
    text = (WEB / "templates" / name).read_text(encoding="utf-8")
    assert "<style" not in text, f"{name} styles itself; put its rules in ds.css"


@pytest.mark.parametrize("name", MOVED)
def test_each_page_names_itself_for_its_ds_css_rules(name: str) -> None:
    text = (WEB / "templates" / name).read_text(encoding="utf-8")
    page = PAGE_OF[name]
    assert re.search(r"\{%\s*block page\s*%\}" + page + r"\{%\s*endblock\s*%\}", text)
    css = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
    assert f'body[data-page="{page}"]' in css


def test_the_shell_puts_the_page_name_on_the_body() -> None:
    shell = (WEB / "templates" / "shell.html").read_text(encoding="utf-8")
    assert 'data-page="{% block page %}{% endblock %}"' in shell
