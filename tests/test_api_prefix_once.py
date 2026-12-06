"""This server's API prefix is written once, in core/paths.py; everything else imports it."""

from __future__ import annotations

import ast
from pathlib import Path

import notesmcp

SRC = Path(notesmcp.__file__).resolve().parent
# Todoist's own API also lives under /api/v1; the two text blocks describe routes to agents.
ALLOWED = {
    "core/paths.py",
    "sources/todoist/client.py",
    "sources/todoist/source.py",
    "agents/mcp_instructions.py",
    "web/api/agents.py",
}


def _literal_uses(root: Path) -> list[str]:
    found = []
    for f in sorted(root.rglob("*.py")):
        relative = f.relative_to(root).as_posix()
        if relative in ALLOWED:
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and node.body
            and isinstance(node.body[0], ast.Expr)
        }
        found += [
            f"{relative}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "/api/v1" in node.value
            and id(node) not in docstrings
        ]
    return found


def test_the_prefix_is_not_written_out_again() -> None:
    assert _literal_uses(SRC) == []


def test_the_guard_catches_a_literal(tmp_path: Path) -> None:
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "x.py").write_text('URL = "/api/v1/items"\n', encoding="utf-8")
    assert _literal_uses(tmp_path) == ["services/x.py:1"]
