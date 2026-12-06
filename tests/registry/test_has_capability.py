"""``has_capability`` answers "registered and declares this capability" in one call."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability

SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp"


@pytest.mark.parametrize("name", lookup.names())
@pytest.mark.parametrize("capability", list(Capability))
def test_matches_the_spec(name: str, capability: Capability) -> None:
    assert lookup.has_capability(name, capability) is (capability in lookup.capabilities(name))


@pytest.mark.parametrize("capability", list(Capability))
def test_an_unknown_name_has_no_capability(capability: Capability) -> None:
    assert lookup.has_capability("nope", capability) is False


def _called(node: ast.AST) -> set[str]:
    return {
        sub.func.attr
        for sub in ast.walk(node)
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
    }


def test_no_module_repeats_the_registered_and_capable_check() -> None:
    repeats = []
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.BoolOp) and {"is_registered", "capabilities"} <= _called(node):
                repeats.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert repeats == []
