"""The provider SDK depends only on what a provider may depend on (audit target layers)."""

from __future__ import annotations

import ast
from pathlib import Path

SDK = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "providers"
ALLOWED = (
    "notesmcp.core",
    "notesmcp.registry",
    "notesmcp.credentials.schema",
    "notesmcp.providers",
)


def _imports(tree: ast.Module) -> list[tuple[str, bool]]:
    """Every first-party import, and whether it sits under ``if TYPE_CHECKING``."""
    found: list[tuple[str, bool]] = []

    def visit(node: ast.AST, type_only: bool) -> None:
        if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
            for child in node.body:
                visit(child, True)
            for child in node.orelse:
                visit(child, type_only)
            return
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.append((node.module, type_only))
        elif isinstance(node, ast.Import):
            found.extend((alias.name, type_only) for alias in node.names)
        for child in ast.iter_child_nodes(node):
            visit(child, type_only)

    visit(tree, False)
    return [(m, t) for m, t in found if m.startswith("notesmcp.")]


def test_the_sdk_imports_nothing_a_provider_may_not() -> None:
    # Type-only imports count too: a provider reading the SDK's types must not need the cache.
    wrong = [
        f"{path.name}: {module}"
        for path in sorted(SDK.glob("*.py"))
        for module, _type_only in _imports(ast.parse(path.read_text(encoding="utf-8")))
        if module != "notesmcp"
        and module not in ALLOWED
        and not module.startswith(tuple(a + "." for a in ALLOWED))
    ]
    assert wrong == []


def test_the_guard_sees_imports_under_type_checking_apart() -> None:
    tree = ast.parse(
        "from typing import TYPE_CHECKING\n"
        "from notesmcp.cache.unified import A\n"
        "if TYPE_CHECKING:\n"
        "    from notesmcp.config import B\n"
    )
    assert _imports(tree) == [("notesmcp.cache.unified", False), ("notesmcp.config", True)]
