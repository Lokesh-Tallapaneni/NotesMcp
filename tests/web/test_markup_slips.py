"""Markup slips a browser hides: a second class attribute, display text used as a switch."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
TAG = re.compile(r"<[a-zA-Z][^<>]*>")
JINJA = re.compile(r"\{%.*?%\}|\{\{.*?\}\}", re.S)


def test_no_template_tag_has_two_class_attributes() -> None:
    """The browser keeps only the first, so the second's classes are lost."""
    twice = [
        f"{path.name}: {tag[:80]}"
        for path in sorted((WEB / "templates").rglob("*.html"))
        for tag in TAG.findall(JINJA.sub("", path.read_text(encoding="utf-8")))
        if len(re.findall(r'\sclass="', tag)) > 1
    ]
    assert twice == []


def test_templates_do_not_branch_on_a_page_title() -> None:
    """A title is wording; a page says what it is with its own value (kind=...)."""
    branching = [
        f"{path.name}:{number}"
        for path in sorted((WEB / "templates").rglob("*.html"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"view_title\s*(==|!=|not in|in)\s*[\"'(]Connect", line)
    ]
    assert branching == []
