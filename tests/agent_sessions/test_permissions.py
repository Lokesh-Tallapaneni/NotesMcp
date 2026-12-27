"""One permission policy for every runtime that asks before a tool (``runtimes/_permissions``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.agent_sessions.runtime import ToolAnswer, ToolAsk
from notesmcp.agent_sessions.runtimes._acp import _tool_call as acp_call
from notesmcp.agent_sessions.runtimes._permissions import MAX_ASK_CHARS, ToolCall, answer, decide
from notesmcp.agent_sessions.runtimes.claude.runtime import _tool_call as claude_call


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


def test_what_cannot_be_shown_whole_is_refused_without_asking() -> None:
    asked: list[ToolAsk] = []

    def person(ask: ToolAsk) -> ToolAnswer:
        asked.append(ask)
        return ToolAnswer(allow=True)

    most = ToolAsk("Run it", "x" * MAX_ASK_CHARS)
    assert answer("ask", person, most).allow and asked == [most]
    refused = answer("ask", person, ToolAsk("Run it", "x" * (MAX_ASK_CHARS + 1)))
    assert not refused.allow and "smaller parts" in refused.reason and asked == [most]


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
        ".opencode/plugins/x.js",
        "opencode.json",
        "opencode.jsonc",
        # Names Windows opens as the ones above, whether or not they exist yet.
        ".opencode./plugins/x.js",
        ".claude /settings.json",
        "opencode.json.",
        "opencode.json::$DATA",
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


@pytest.mark.parametrize(("mode", "expected"), [("ask", "ask"), ("read-only", "deny")])
@pytest.mark.parametrize("kind", ["read", "edit"])
def test_a_call_that_names_no_path_is_not_inside_the_folder(
    tmp_path: Path, mode: str, expected: str, kind: str
) -> None:
    call = ToolCall(kind=kind)  # type: ignore[arg-type]
    assert decide(mode, call, tmp_path) == expected


@pytest.mark.parametrize(
    ("tool", "args", "expected"),
    [
        ("Grep", {"pattern": "token"}, "allow"),  # no path: Claude's folder, the agent's own
        ("Glob", {"pattern": "**/*.py"}, "allow"),
        ("LS", {}, "allow"),
        ("Glob", {"pattern": "/etc/*"}, "ask"),
        ("Glob", {"pattern": "../**/*.key"}, "ask"),
        ("Glob", {"pattern": "*.py", "path": "/"}, "ask"),
        ("Grep", {"pattern": "token", "path": ".."}, "ask"),
        ("Read", {}, "ask"),  # a read that names nothing is not trusted
    ],
)
def test_claude_searches_are_judged_by_where_they_look(
    tmp_path: Path, tool: str, args: dict[str, str], expected: str
) -> None:
    assert decide("ask", claude_call(tool, args), tmp_path) == expected


def test_an_acp_read_must_name_what_it_reads_but_thinking_needs_nothing(tmp_path: Path) -> None:
    assert decide("ask", acp_call({"kind": "search", "title": "search files"}), tmp_path) == "ask"
    assert decide("ask", acp_call({"kind": "think", "title": "plan"}), tmp_path) == "allow"
