"""One permission policy for every runtime that asks before a tool (``runtimes/_permissions``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.agent_sessions.runtime import ToolAnswer, ToolAsk
from notesmcp.agent_sessions.runtimes._permissions import ToolCall, answer, decide


@pytest.mark.parametrize(
    ("mode", "kind", "inside", "expected"),
    [
        ("read-only", "read", True, "allow"),
        ("read-only", "edit", True, "deny"),
        ("read-only", "read", False, "deny"),
        ("edit", "edit", True, "allow"),
        ("edit", "other", True, "deny"),
        ("ask", "read", True, "allow"),
        ("ask", "read", False, "ask"),
        ("ask", "edit", True, "ask"),
        ("ask", "other", True, "ask"),
        ("full", "other", False, "allow"),
    ],
)
def test_each_mode_decides(
    tmp_path: Path, mode: str, kind: str, inside: bool, expected: str
) -> None:
    path = tmp_path / "a.txt" if inside else tmp_path.parent / "elsewhere.txt"
    call = ToolCall(kind=kind, paths=(str(path),))  # type: ignore[arg-type]
    assert decide(mode, call, tmp_path) == expected


def test_this_servers_own_tools_never_ask(tmp_path: Path) -> None:
    assert decide("ask", ToolCall(kind="other", notesmcp=True), tmp_path) == "allow"


def test_the_person_answers_only_what_the_mode_leaves_to_them() -> None:
    asked: list[ToolAsk] = []

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(allow=False, reason="no thanks")

    ask = ToolAsk("Run npm test", "npm test")
    assert answer("ask", person, ask) == ToolAnswer(False, "no thanks")
    assert answer("allow", person, ask).allow and asked == [ask]
    refused = answer("ask", None, ask)
    assert not refused.allow and "do not allow" in refused.reason


def test_a_relative_path_is_read_from_the_agents_folder(tmp_path: Path) -> None:
    assert decide("edit", ToolCall(kind="edit", paths=("note.txt",)), tmp_path) == "allow"
    assert decide("edit", ToolCall(kind="edit", paths=("../x.txt",)), tmp_path) == "deny"


@pytest.mark.parametrize(
    "path",
    [
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".CLAUDE/hooks.json",
        ".mcp.json",
        ".git/hooks/pre-commit",
        ".git/config",
        ".codex/config.toml",
        "sub/../.claude/settings.json",
    ],
)
def test_an_edit_to_the_folders_tool_settings_is_not_an_edit(tmp_path: Path, path: str) -> None:
    # Such a file can grant the agent commands or hooks its mode refuses, from its next start.
    call = ToolCall(kind="edit", paths=(str(tmp_path / path),))
    assert decide("edit", call, tmp_path) == "deny"
    assert decide("ask", call, tmp_path) == "ask"
    assert decide("full", call, tmp_path) == "allow"


def test_reading_the_folders_tool_settings_and_editing_look_alikes_still_work(
    tmp_path: Path,
) -> None:
    read = ToolCall(kind="read", paths=(str(tmp_path / ".claude/settings.json"),))
    assert decide("read-only", read, tmp_path) == "allow"
    for path in ("docs/.claude/notes.md", ".claudeignore", ".github/workflows/ci.yml"):
        edit = ToolCall(kind="edit", paths=(str(tmp_path / path),))
        assert decide("edit", edit, tmp_path) == "allow", path
