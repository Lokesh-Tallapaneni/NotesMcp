"""Todoist owns its repeats: the phrase it reads and the label it reports."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.recurrence import parse_rule
from notesmcp.sources.todoist.source import TodoistSource


@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("daily", "every day"),
        ("weekly", "every week"),
        ("every other week", "every 2 weeks"),
        ("every 3 days", "every 3 days"),
        ("monthly", "every month"),
        ("yearly", "every year"),
        ("every weekday", "every weekday"),
    ],
)
def test_the_text_sent_to_todoist(text: str, phrase: str) -> None:
    assert TodoistSource.format_repeat(parse_rule(text)) == phrase


@pytest.mark.parametrize(
    ("payload", "label"),
    [
        ({"due": {"is_recurring": True, "string": "every other day"}}, "every other day"),
        ({"due": {"is_recurring": False, "string": "tomorrow"}}, None),
        ({"due": {"is_recurring": True, "string": ""}}, None),
        ({"due": None}, None),
        ({}, None),
    ],
)
def test_the_repeat_todoist_reports(payload: dict[str, Any], label: str | None) -> None:
    assert TodoistSource.repeat_label(payload) == label
