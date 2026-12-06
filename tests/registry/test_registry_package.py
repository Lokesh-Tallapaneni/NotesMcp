"""Guards for the provider registry package (registry-architecture-plan.md, phase 1).

``notesmcp.registry`` may import only the standard library, ``notesmcp.credentials.schema``,
``notesmcp.core.errors`` and itself, so specs load without httpx or any provider module.
"""

from __future__ import annotations

import ast
import importlib
import subprocess
import sys
from pathlib import Path

import pytest

REGISTRY_DIR = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "registry"
ALLOWED_FIRST_PARTY = ("notesmcp.credentials.schema", "notesmcp.core.errors", "notesmcp.registry")
PHASE_1 = pytest.mark.xfail(strict=True, reason="flips in phase 1: the registry package lands")

_IMPORT_PROBE = """
import sys
import notesmcp.registry.spec
heavy = sorted(
    m for m in sys.modules
    if m == "httpx" or m.startswith(("httpx.", "notesmcp.sources", "notesmcp.adapters"))
)
print(heavy)
sys.exit(1 if heavy else 0)
"""


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


def _is_allowed(module: str) -> bool:
    if module.split(".", 1)[0] in sys.stdlib_module_names:
        return True
    return any(module == ok or module.startswith(ok + ".") for ok in ALLOWED_FIRST_PARTY)


@PHASE_1
def test_the_registry_package_exists() -> None:
    importlib.import_module("notesmcp.registry")


@PHASE_1
def test_specs_import_light() -> None:
    probe = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE], capture_output=True, text=True, check=False
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr


@PHASE_1
def test_registry_imports_only_stdlib_schema_and_errors() -> None:
    files = sorted(REGISTRY_DIR.glob("*.py"))
    assert files, "src/notesmcp/registry has no modules"
    offending = {
        f"{path.name}: {module}"
        for path in files
        for module in _imported_modules(path)
        if not _is_allowed(module)
    }
    assert not offending
