"""SQL runs only in ``cache/``, ``storage/`` and ``adapters/``; the rest call cache methods.

A statement run elsewhere bypasses the store a Postgres port (WP9) would replace, and reads tables
the cache owns. The allow-list holds today's sites (audit P1-4) and may only shrink.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp"
_SQL_CALLS = {"execute", "executemany", "executescript"}
_OWNERS = ("cache/", "storage/", "adapters/")

ALLOWED = {}
# Statements on another program's database, which no cache method could own.
NOT_OUR_DATABASE = {
    # OpenCode's saved API keys, read only.
    "agent_sessions/runtimes/opencode/signin.py": 1,
}


def _sql_sites() -> Counter[str]:
    sites: Counter[str] = Counter()
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith(_OWNERS):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in _SQL_CALLS
            ):
                sites[rel] += 1
    return sites


def test_sql_outside_the_cache_only_shrinks() -> None:
    sites = _sql_sites()
    foreign = {f: sites.pop(f, 0) for f in NOT_OUR_DATABASE}
    assert foreign == NOT_OUR_DATABASE
    grown = {f: n for f, n in sites.items() if n > ALLOWED.get(f, 0)}
    assert not grown, f"move these statements into a cache/ mixin: {grown}"
    shrunk = {f: (ALLOWED[f], sites.get(f, 0)) for f in ALLOWED if sites.get(f, 0) < ALLOWED[f]}
    assert not shrunk, f"lower ALLOWED to the new counts: {shrunk}"
