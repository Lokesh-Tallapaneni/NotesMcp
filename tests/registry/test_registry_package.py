"""Guards for the provider registry package (registry-architecture-plan.md, phases 1 and 2A).

At module level ``notesmcp.registry`` may import only the standard library,
``notesmcp.credentials.schema``, ``notesmcp.core.errors``, itself and providers' ``spec`` modules,
so specs load without httpx, dateparser (about 140 ms) or any provider code. Typed loaders
import their provider class inside the function body.
"""

from __future__ import annotations

import ast
import importlib
import subprocess
import sys
from pathlib import Path

REGISTRY_DIR = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "registry"
ALLOWED_FIRST_PARTY = ("notesmcp.credentials.schema", "notesmcp.core.errors", "notesmcp.registry")

_IMPORT_PROBE = """
import sys
import notesmcp.registry
from notesmcp.registry import lookup
lookup.specs()
lookup.catalog()
# A provider's spec module and its (empty) folder package are light; nothing else of it is.
def provider_code(m):
    if not m.startswith("notesmcp.sources"):
        return False
    return not (m.endswith(".spec") or hasattr(sys.modules[m], "__path__"))
heavy = sorted(
    m for m in sys.modules
    if m in ("httpx", "dateparser", "notesmcp.core.dates")
    or m.startswith(("httpx.", "dateparser.", "notesmcp.adapters"))
    or provider_code(m)
)
print(heavy)
sys.exit(1 if heavy else 0)
"""


def _module_level_imports(tree: ast.Module) -> set[str]:
    """Imports run at import time: outside function bodies and ``if TYPE_CHECKING:`` blocks."""
    modules: set[str] = set()
    stack: list[ast.AST] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            continue
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            stack.extend(node.orelse)
            continue
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
        stack.extend(ast.iter_child_nodes(node))
    return modules


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _is_allowed(module: str) -> bool:
    if module.split(".", 1)[0] in sys.stdlib_module_names:
        return True
    if module.startswith("notesmcp.sources.") and module.endswith(".spec"):
        return True  # a provider's spec module, itself held light by test_provider_folders.py
    return any(module == ok or module.startswith(ok + ".") for ok in ALLOWED_FIRST_PARTY)


def _registry_trees() -> list[tuple[str, ast.Module]]:
    files = sorted(REGISTRY_DIR.glob("*.py"))
    assert files, "src/notesmcp/registry has no modules"
    return [(p.name, ast.parse(p.read_text(encoding="utf-8"))) for p in files]


def test_the_registry_package_exists() -> None:
    importlib.import_module("notesmcp.registry")


def test_specs_import_light() -> None:
    probe = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE], capture_output=True, text=True, check=False
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr


def test_registry_imports_only_stdlib_schema_and_errors_at_module_level() -> None:
    offending = {
        f"{name}: {module}"
        for name, tree in _registry_trees()
        for module in _module_level_imports(tree)
        if not _is_allowed(module)
    }
    assert not offending


def test_the_guard_ignores_function_body_imports_only() -> None:
    tree = ast.parse(
        "import json\n"
        "if True:\n    import httpx\n"
        "class C:\n    import yaml\n"
        "def load():\n    from notesmcp.sources.local.source import LocalSource\n"
        "if TYPE_CHECKING:\n    import pydantic\nelse:\n    import attrs\n"
        "if typing.TYPE_CHECKING:\n    import msgspec\n"
    )
    assert _module_level_imports(tree) == {"json", "httpx", "yaml", "attrs"}


def test_loaders_are_typed_imports_not_module_path_strings() -> None:
    # importlib with a module string is invisible to mypy and rename tools. Discovery is the one
    # exception: it scans for spec modules it cannot name in advance.
    uses = {
        name
        for name, tree in _registry_trees()
        if name != "discovery.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        and any(
            "importlib" in (alias.name, getattr(node, "module", None) or "") for alias in node.names
        )
    }
    assert not uses
