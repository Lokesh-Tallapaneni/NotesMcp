"""Timeouts use ``asyncio.timeout``: before Python 3.12 ``asyncio.wait_for`` can lose a cancellation
that comes as its wait ends, so a loop told to stop runs on and the server never shuts down."""

from __future__ import annotations

import ast
from pathlib import Path

import notesmcp

SRC = Path(notesmcp.__file__).resolve().parent


def test_the_server_never_uses_wait_for() -> None:
    found = [
        f"{path.relative_to(SRC).as_posix()}:{node.lineno}"
        for path in sorted(SRC.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if (isinstance(node, ast.Attribute) and node.attr == "wait_for")
        or (isinstance(node, ast.ImportFrom) and any(a.name == "wait_for" for a in node.names))
    ]
    assert found == []
