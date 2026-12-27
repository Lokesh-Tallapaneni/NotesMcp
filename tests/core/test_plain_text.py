"""The one plain line a list shows of a Markdown message."""

from __future__ import annotations

import pytest

from notesmcp.core.plain_text import first_plain_line


@pytest.mark.parametrize(
    ("body", "line"),
    [
        ("Done, all tests pass.", "Done, all tests pass."),
        ("## Summary\n\nIt works.", "Summary"),
        ("**Fixed** the `login` bug, *twice*", "Fixed the login bug, twice"),
        ("- [x] Ship it\n- [ ] Rest", "Ship it"),
        ("1. First\n2. Second", "First"),
        ("> quoted words", "quoted words"),
        ("See [the PR](https://example.com/1) and [[Roadmap|the plan]]", "See the PR and the plan"),
        ("Hi @[Ada](person:p1), look", "Hi @Ada, look"),
        ("```python\nprint(1)\n```", "print(1)"),
        ("| Name | State |\n|---|---|\n| a | b |", "Name · State"),
        ("---\n\nAfter a rule", "After a rule"),
        ("~~old~~ new", "old new"),
        ("first line\nsecond line", "first line"),
        ("2 * 3 * 4 = 24, snake_case_name", "2 * 3 * 4 = 24, snake_case_name"),
        ("Use List<T> here", "Use List<T> here"),
        ("<div>x</div>", "<div>x</div>"),
        ("Rename `__init__` and \\*\\*this\\*\\*", "Rename __init__ and **this**"),
        ("```\n**kwargs, [[1]]\n```", "**kwargs, [[1]]"),
        ("![Graph](attachment:a1)", "Graph"),
        ("---", "---"),
        ("  \n ", ""),
        ("", ""),
    ],
)
def test_a_message_reads_as_its_first_line_of_words(body: str, line: str) -> None:
    assert first_plain_line(body) == line


def test_a_very_long_message_is_read_only_at_its_start() -> None:
    assert first_plain_line("# Start\n" + "x " * 500_000) == "Start"
