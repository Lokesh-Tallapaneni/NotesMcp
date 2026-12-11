"""SQL in ``cache/`` is written once for SQLite and Postgres (WP9, US-9).

Constructs only SQLite understands are counted per file; ``ALLOWED`` holds today's counts and may
only shrink. A SQLite function the cache keeps calling by name (``SHIMMED``) must have its Postgres
twin in ``storage/postgres/functions.sql``. Running the whole suite on Postgres proves the rest.
"""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp"
CACHE = SRC / "cache"
POSTGRES_FUNCTIONS = SRC / "storage" / "postgres" / "functions.sql"

# SQLite functions written in cache SQL that Postgres answers the same way through functions.sql.
SHIMMED = ("julianday", "json_extract", "json_type", "json_each", "json_valid", "instr", "ulower")

FORBIDDEN: dict[str, re.Pattern[str]] = {
    "or-ignore": re.compile(r"\b(INSERT|UPDATE)\s+OR\s+IGNORE\b", re.I),
    "or-replace": re.compile(r"\b(INSERT|UPDATE)\s+OR\s+REPLACE\b", re.I),
    "rowid": re.compile(r"\browid\b", re.I),
    "datetime": re.compile(r"(?<![._])\b(date|datetime|time)\s*\(", re.I),
    "json-write": re.compile(r"\bjson_(set|insert|replace|remove|patch|object|array)\s*\(", re.I),
    "strftime": re.compile(r"(?<!local_)\bstrftime\s*\(", re.I),
    "group_concat": re.compile(r"\bgroup_concat\s*\(", re.I),
    # A forced index is db.index_hint(name), which Postgres answers with nothing.
    "indexed-by": re.compile(r"\bINDEXED\s+BY\b", re.I),
    "where-1": re.compile(r"\bWHERE\s+1\b(?!\s*=)", re.I),
    # SQLite's null-safe "a IS NOT b"; Postgres spells it IS DISTINCT FROM (SQLite 3.39+ too).
    # Upper case only: SQL here is written in capitals, and English messages say "is not".
    "is-not-value": re.compile(r"\bIS\s+NOT\s+(?!NULL\b|DISTINCT\b)"),
}

# "<file>:<construct>" -> how many sites remain; lower it when a site goes, never raise it.
ALLOWED: Counter[str] = Counter({})


def _strings(tree: ast.AST) -> list[str]:
    """Each string literal in the module except docstrings; an f-string gives its literal parts."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            found.append(node.value)
    return found


def _modules() -> list[tuple[str, list[str]]]:
    return [
        (path.name, _strings(ast.parse(path.read_text(encoding="utf-8"))))
        for path in sorted(CACHE.glob("*.py"))
    ]


def _counts() -> Counter[str]:
    counts: Counter[str] = Counter()
    for name, strings in _modules():
        for text in strings:
            for construct, pattern in FORBIDDEN.items():
                counts[f"{name}:{construct}"] += len(pattern.findall(text))
    return +counts


def test_cache_sql_uses_only_portable_constructs() -> None:
    counts = _counts()
    grown = {k: n for k, n in counts.items() if n > ALLOWED.get(k, 0)}
    assert not grown, f"SQLite-only SQL in cache/ (use portable SQL or db.dialect): {grown}"
    shrunk = {k: (ALLOWED[k], counts.get(k, 0)) for k in ALLOWED if counts.get(k, 0) < ALLOWED[k]}
    assert not shrunk, f"lower ALLOWED to the new counts: {shrunk}"


def test_each_shimmed_function_has_its_postgres_twin() -> None:
    defined = set(
        re.findall(
            r"CREATE OR REPLACE FUNCTION (\w+)\s*\(", POSTGRES_FUNCTIONS.read_text(encoding="utf-8")
        )
    )
    assert set(SHIMMED) <= defined, f"no Postgres twin in functions.sql: {set(SHIMMED) - defined}"


def test_the_checks_catch_each_construct() -> None:
    # The scanner itself: each forbidden spelling is found, a portable one is not.
    assert FORBIDDEN["or-ignore"].search("UPDATE OR IGNORE item_tags SET tag_id = ?")
    assert FORBIDDEN["where-1"].search("SELECT * FROM items WHERE 1 AND x")
    assert not FORBIDDEN["where-1"].search("SELECT * FROM t WHERE 1 = 1")
    assert FORBIDDEN["is-not-value"].search("OR items.title IS NOT excluded.title")
    assert not FORBIDDEN["is-not-value"].search("WHERE due_at IS NOT NULL")
    assert not FORBIDDEN["is-not-value"].search("a IS NOT DISTINCT FROM b")
    assert not FORBIDDEN["is-not-value"].search("{person!r} is not one of the people")
    assert not FORBIDDEN["strftime"].search("local_strftime(i.due_at, '%Y', ?)")
    assert FORBIDDEN["datetime"].search("AND datetime(i.done_at) >= datetime(?)")
    assert not FORBIDDEN["datetime"].search("datetime.now(UTC)")
    assert FORBIDDEN["json-write"].search("SET raw_payload = json_set(raw_payload, '$.a', 1)")
    tree = ast.parse('"""Doc with rowid."""\nQ = f"SELECT rowid FROM t WHERE id = {x}"\n')
    assert _strings(tree) == ["SELECT rowid FROM t WHERE id = "]
