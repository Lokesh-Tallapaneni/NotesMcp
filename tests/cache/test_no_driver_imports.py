"""``cache/`` talks to the ``Database`` contract only; no module imports a driver (WP9, US-8)."""

from __future__ import annotations

import ast
from pathlib import Path

CACHE = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "cache"
_DRIVERS = {"sqlite3", "aiosqlite", "psycopg", "psycopg_pool"}


def _imported_roots(path: Path) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_no_cache_module_imports_a_database_driver() -> None:
    found = {
        path.name: sorted(_imported_roots(path) & _DRIVERS)
        for path in sorted(CACHE.glob("*.py"))
        if _imported_roots(path) & _DRIVERS
    }
    assert not found, f"use notesmcp.storage instead of a driver: {found}"
