"""The one-line label a running step gets: what the agent did, never what the tool returned."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.agent_sessions.runtime import step_label


@pytest.mark.parametrize(
    ("tool", "args", "label"),
    [
        ("Read", {"file_path": "src/login.js"}, "Read src/login.js"),
        (
            "Edit",
            {"file_path": "src/a.py", "old_string": "x", "new_string": "y"},
            "Edited src/a.py",
        ),
        ("Write", {"file_path": "notes.md", "content": "secret"}, "Edited notes.md"),
        ("NotebookEdit", {"notebook_path": "a.ipynb"}, "Edited a.ipynb"),
        ("Bash", {"command": "npm test"}, "Ran npm test"),
        ("Bash", {"command": "echo " + "x" * 100}, "Ran echo " + "x" * 54 + "…"),
        ("Bash", {"command": ["git", "status"]}, "Ran git status"),
        ("Grep", {"pattern": "TODO"}, "Searched TODO"),
        ("Glob", {"pattern": "**/*.py"}, "Searched **/*.py"),
        ("mcp__notesmcp__find_items", {"query": "x"}, "NotesMCP: find_items"),
        ("WebFetch", {"url": "https://example.com"}, "WebFetch"),
        ("Read", {}, "Read"),
    ],
)
def test_step_label(tool: str, args: dict[str, Any], label: str) -> None:
    assert step_label(tool, args) == label
