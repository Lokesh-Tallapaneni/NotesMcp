"""Services check their invariants with typed errors: ``python -O`` strips ``assert``."""

from __future__ import annotations

import ast
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "services"


def test_no_service_uses_assert_at_runtime() -> None:
    found = [
        f"{py.name}:{node.lineno}"
        for py in sorted(SERVICES.rglob("*.py"))
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8")))
        if isinstance(node, ast.Assert)
    ]
    assert found == []
