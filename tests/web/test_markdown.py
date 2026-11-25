import re

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.services.markdown import render_markdown, toggle_task_line


def test_renders_basic_markdown() -> None:
    out = render_markdown("# Hello\n\n- a\n- b")
    assert "<h1>Hello</h1>" in out
    assert "<li>a</li>" in out


def test_strips_raw_html() -> None:
    out = render_markdown("<script>alert(1)</script>")
    assert "<script>" not in out


def test_rewrites_internal_item_link() -> None:
    out = render_markdown("see [[item:01ABCDEFGHIJKLMNOPQRSTUVWX]]")
    assert "/item/01ABCDEFGHIJKLMNOPQRSTUVWX" in out


def test_rewrites_internal_project_link() -> None:
    out = render_markdown("see [[project:01ABCDEFGHIJKLMNOPQRSTUVWX]]")
    assert "/projects/01ABCDEFGHIJKLMNOPQRSTUVWX" in out


def test_code_block_highlighted() -> None:
    out = render_markdown("```python\nprint(1)\n```")
    assert '<pre class="hl">' in out and out.count("<pre") == 1  # one block, token spans inside


def test_task_checkboxes_are_clickable_and_carry_source_line() -> None:
    html = render_markdown("intro\n\n- [ ] a\n- [x] b")
    assert 'data-task-line="2"' in html
    assert 'data-task-line="3"' in html
    assert "disabled" not in html


def test_code_block_task_syntax_gets_no_checkbox() -> None:
    assert "data-task-line" not in render_markdown("```\n- [ ] code\n```")


@pytest.mark.parametrize(
    ("line", "checked", "expected"),
    [
        (2, True, "intro\n\n- [x] a\n  1. [X] b"),
        (3, False, "intro\n\n- [ ] a\n  1. [ ] b"),
    ],
)
def test_toggle_task_line_rewrites_only_that_line(line: int, checked: bool, expected: str) -> None:
    body = "intro\n\n- [ ] a\n  1. [X] b"
    assert toggle_task_line(body, line, checked) == expected


@pytest.mark.parametrize("line", [0, 99])
def test_toggle_task_line_rejects_non_task_or_out_of_range(line: int) -> None:
    with pytest.raises(ValidationError):
        toggle_task_line("plain\n- [ ] a", line, True)


def test_a_task_inside_a_quote_can_be_ticked() -> None:
    body = "> - [ ] quoted\n> - [x] done one"
    assert toggle_task_line(body, 0, True) == "> - [x] quoted\n> - [x] done one"
    assert toggle_task_line(body, 1, False) == "> - [ ] quoted\n> - [ ] done one"


@pytest.mark.parametrize(
    "body",
    [
        "```\n- [ ] in a fence\n```",
        "    - [ ] indented code",
        "text\n\n    - [ ] indented code",
    ],
)
def test_a_checkbox_shaped_line_in_code_is_never_rewritten(body: str) -> None:
    line = next(i for i, text in enumerate(body.split("\n")) if "[ ]" in text)
    with pytest.raises(ValidationError):
        toggle_task_line(body, line, True)


def test_every_checkbox_the_page_offers_can_be_ticked() -> None:
    from notesmcp.services.markdown import task_lines

    body = "intro\n\n- [ ] a\n  1. [x] b\n\n> - [ ] c\n\n```\n- [ ] code\n```"
    offered = {int(n) for n in re.findall(r'data-task-line="(\d+)"', render_markdown(body))}
    assert offered == task_lines(body)
    for line in offered:
        toggle_task_line(body, line, True)
