"""A fresh database on each backend, migrated to head, has the same tables, keys, indexes,
defaults, CHECKs and triggers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from notesmcp.cache.unified import UnifiedCache
from tests.databases import fresh_postgres_dsn, make_postgres_cache, make_sqlite_cache

# SQLite's FTS5 shadow tables and Postgres's tsvector table differ by design (search, task 9.8).
_SEARCH = re.compile(r"^items_search")
# Declared SQLite type -> the Postgres types the baseline may use for it.
_TYPES = {
    "TEXT": {"text"},
    "INTEGER": {"integer", "bigint"},
    "BLOB": {"bytea"},
}

Catalog = dict[str, Any]
# Index keys that differ on purpose. A fixed difference must leave this list, so it only shrinks.
_KNOWN_INDEX_DIFFERENCES: set[str] = set()


async def _rows(cache: UnifiedCache, sql: str, params: tuple[Any, ...] = ()) -> list[Any]:
    return list(await cache._db.fetch_all(sql, params))


def _key(text: str) -> str:
    key = re.sub(r"[\s\"]", "", text).lower().replace("public.", "")
    # Postgres prints a literal with its implied type, as (0)::doubleprecision.
    return re.sub(r"\((-?\d+(?:\.\d+)?)\)::[a-z]+", r"\1", key)


_LITE_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
_LITE_COLUMNS = 'SELECT name, type, "notnull", pk, dflt_value FROM pragma_table_info(?)'
_LITE_INDEXES = (
    "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL"
)
_LITE_UNIQUES = 'SELECT name, origin FROM pragma_index_list(?) WHERE "unique" = 1'
_LITE_KEYS = "SELECT name, coll FROM pragma_index_xinfo(?) WHERE key = 1 ORDER BY seqno"
_LITE_FKS = 'SELECT "from", "table", "to", on_delete FROM pragma_foreign_key_list(?)'
_PG_TABLES = (
    "SELECT table_name FROM information_schema.tables "
    "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
)
_PG_COLUMNS = (
    "SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns "
    "WHERE table_schema = current_schema() AND table_name = ?"
)
_PG_INDEXES = (
    "SELECT c.relname, pg_get_indexdef(i.indexrelid) FROM pg_index i "
    "JOIN pg_class c ON c.oid = i.indexrelid "
    "WHERE i.indrelid = ?::regclass AND NOT i.indisprimary AND NOT i.indisunique"
)
_PG_PK = (
    "SELECT a.attname FROM pg_index i "
    "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
    "WHERE i.indrelid = ?::regclass AND i.indisprimary "
    "ORDER BY array_position(i.indkey::int2[], a.attnum)"
)
_PG_UNIQUES = (
    "SELECT indexrelid FROM pg_index "
    "WHERE indrelid = ?::regclass AND indisunique AND NOT indisprimary"
)
_PG_FKS = (
    "SELECT src.attname, c.confrelid::regclass::text, dst.attname, c.confdeltype "
    "FROM pg_constraint c "
    "JOIN pg_attribute src ON src.attrelid = c.conrelid AND src.attnum = c.conkey[1] "
    "JOIN pg_attribute dst ON dst.attrelid = c.confrelid AND dst.attnum = c.confkey[1] "
    "WHERE c.conrelid = ?::regclass AND c.contype = 'f'"
)
_PG_ACTIONS = {"c": "CASCADE", "a": "NO ACTION", "n": "SET NULL", "r": "RESTRICT"}
_LITE_TABLE_SQL = "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?"
_PG_CHECKS = (
    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
    "WHERE conrelid = ?::regclass AND contype = 'c'"
)


def _check_bodies(create_table: str) -> list[str]:
    """The text of every CHECK (...) in a CREATE TABLE statement, nested parentheses and all."""
    bodies = []
    for found in re.finditer(r"\bCHECK\s*\(", create_table, re.IGNORECASE):
        depth, start = 1, found.end()
        for at in range(start, len(create_table)):
            depth += {"(": 1, ")": -1}.get(create_table[at], 0)
            if depth == 0:
                bodies.append(create_table[start:at])
                break
    return bodies


def _check_key(body: str, columns: set[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """A CHECK either backend can print: the table's columns it names and its literals.

    The two print the same rule differently (``IN ('a', 'b')`` and ``= ANY (ARRAY['a'::text,
    'b'::text])``); a value or a column on one side only is what drifts.
    """
    bare = re.sub(r"'[^']*'", "", body)
    named = set(re.findall(r"[A-Za-z_]\w*", bare)) & columns
    values = set(re.findall(r"'([^']*)'", body)) | set(re.findall(r"\b\d+\b", bare))
    return tuple(sorted(named)), tuple(sorted(values))


# Postgres stores a 0/1 flag as INTEGER with CHECK (x IN (0, 1)); SQLite has no such CHECK.
_FLAG = ("0", "1")


def _check_differences(table: str, lite: set[Any], pg: set[Any]) -> list[str]:
    """Each column's CHECK values must agree; a CHECK on SQLite only, or on Postgres only that is
    not a 0/1 flag, is reported."""
    found = []
    lite_by, pg_by = dict(lite), dict(pg)
    for cols in sorted(set(lite_by) | set(pg_by)):
        left, right = lite_by.get(cols), pg_by.get(cols)
        if left is None and right == _FLAG and len(cols) == 1:
            continue
        if left != right:
            found.append(f"{table} check on {cols}: SQLite {left} but Postgres {right}")
    return found


async def _lite_unique_key(cache: UnifiedCache, index: str) -> tuple[str, ...]:
    keys = await _rows(cache, _LITE_KEYS, (index,))
    if all(k["name"] is not None for k in keys):
        # NOCASE is a collation of the same name on Postgres (functions.sql).
        return tuple(
            _key(
                f"{k['name']} COLLATE nocase"
                if (k["coll"] or "").upper() == "NOCASE"
                else k["name"]
            )
            for k in keys
        )
    row = await cache._db.fetch_one("SELECT sql FROM sqlite_master WHERE name = ?", (index,))
    # A lower(x) key is the nocase collation on Postgres: both compare without case.
    return tuple(
        re.sub(r"^lower\((\w+)\)$", r"\1collatenocase", key)
        for key in _index_keys(str(row[0]) if row else "")
    )


def _default(value: object) -> str | None:
    """A column default as both backends can state it: no casts, quotes or outer parentheses."""
    if value is None:
        return None
    text = re.sub(r"::[a-z ]+(\[\])?", "", str(value))
    while text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
    return _key(text)


def _index_keys(create_index: str) -> tuple[str, ...]:
    """The keys of ``CREATE INDEX x ON t (a, lower(b)) WHERE ...``, split at top-level commas."""
    start = create_index.index("(")
    depth, parts, current = 0, [], ""
    for ch in create_index[start + 1 :]:
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    return tuple(_key(part) for part in [*parts, current])


async def _sqlite_catalog(cache: UnifiedCache) -> Catalog:
    tables: Catalog = {}
    for (table,) in [tuple(r) for r in await _rows(cache, _LITE_TABLES)]:
        if _SEARCH.match(table):
            continue
        cols = await _rows(cache, _LITE_COLUMNS, (table,))
        pk = tuple(r["name"] for r in sorted((r for r in cols if r["pk"]), key=lambda r: r["pk"]))
        uniques = {
            await _lite_unique_key(cache, index["name"])
            for index in await _rows(cache, _LITE_UNIQUES, (table,))
            if index["origin"] != "pk"
        }
        fks = {(r[0], r[1], r[2], r[3].upper()) for r in await _rows(cache, _LITE_FKS, (table,))}
        unique_names = {i["name"] for i in await _rows(cache, _LITE_UNIQUES, (table,))}
        # A lower(x) key is the nocase collation on Postgres: both compare without case.
        indexes = {
            str(r[0]): tuple(
                re.sub(r"^lower\((\w+)\)$", r"\1collatenocase", key)
                for key in _index_keys(str(r[1]))
            )
            for r in await _rows(cache, _LITE_INDEXES, (table,))
            if r[0] not in unique_names
        }
        (create,) = (await _rows(cache, _LITE_TABLE_SQL, (table,)))[0]
        names = {str(r["name"]) for r in cols}
        tables[table] = {
            "check": {_check_key(b, names) for b in _check_bodies(str(create))},
            "columns": {
                r["name"]: (r["type"].upper(), bool(r["notnull"]) or r["name"] in pk) for r in cols
            },
            "pk": pk,
            "unique": uniques,
            "fk": fks,
            "index": indexes,
            "default": {r["name"]: _default(r["dflt_value"]) for r in cols},
        }
    return tables


async def _postgres_catalog(cache: UnifiedCache) -> Catalog:
    tables: Catalog = {}
    for (table,) in [tuple(r) for r in await _rows(cache, _PG_TABLES)]:
        if _SEARCH.match(table):
            continue
        uniques = set()
        for (index_id,) in [tuple(r) for r in await _rows(cache, _PG_UNIQUES, (table,))]:
            # The whole definition: the per-column form leaves the collation out.
            (definition,) = (await _rows(cache, "SELECT pg_get_indexdef(?)", (index_id,)))[0]
            uniques.add(_index_keys(str(definition)))
        columns = await _rows(cache, _PG_COLUMNS, (table,))
        names = {str(r[0]) for r in columns}
        tables[table] = {
            "check": {
                _check_key(body, names)
                for (definition,) in [tuple(r) for r in await _rows(cache, _PG_CHECKS, (table,))]
                for body in _check_bodies(str(definition))
            },
            "columns": {r[0]: (r[1], r[2] == "NO") for r in columns},
            "index": {
                str(r[0]): _index_keys(str(r[1]))
                for r in await _rows(cache, _PG_INDEXES, (table,))
                if not _SEARCH.match(str(r[0]))
            },
            "default": {r[0]: _default(r[3]) for r in columns},
            "pk": tuple(r[0] for r in await _rows(cache, _PG_PK, (table,))),
            "unique": uniques,
            "fk": {
                (r[0], r[1], r[2], _PG_ACTIONS[r[3]]) for r in await _rows(cache, _PG_FKS, (table,))
            },
        }
    return tables


def _differences(sqlite: Catalog, postgres: Catalog) -> list[str]:
    found = [f"table {t} only on SQLite" for t in sorted(set(sqlite) - set(postgres))]
    found += [f"table {t} only on Postgres" for t in sorted(set(postgres) - set(sqlite))]
    for table in sorted(set(sqlite) & set(postgres)):
        lite, pg = sqlite[table], postgres[table]
        for col in sorted(set(lite["columns"]) | set(pg["columns"])):
            if col not in pg["columns"] or col not in lite["columns"]:
                found.append(f"{table}.{col} is on one backend only")
                continue
            (lite_type, lite_null), (pg_type, pg_null) = lite["columns"][col], pg["columns"][col]
            if pg_type not in _TYPES.get(lite_type, {pg_type}):
                found.append(f"{table}.{col}: SQLite {lite_type} but Postgres {pg_type}")
            if lite_null != pg_null:
                found.append(f"{table}.{col}: NOT NULL on one backend only")
        found += _check_differences(table, lite["check"], pg["check"])
        for part in ("pk", "unique", "fk"):
            if lite[part] != pg[part]:
                found.append(f"{table} {part}: SQLite {lite[part]} but Postgres {pg[part]}")
        for part in ("index", "default"):
            for name in sorted(set(lite[part]) | set(pg[part])):
                left, right = lite[part].get(name, "missing"), pg[part].get(name, "missing")
                if left != right:
                    found.append(f"{table} {part} {name}: SQLite {left} but Postgres {right}")
    return found


async def test_both_backends_migrate_to_the_same_schema(
    postgres_container: Any, tmp_path: Path
) -> None:
    sqlite = make_sqlite_cache(tmp_path / "parity.db")
    postgres = make_postgres_cache(await fresh_postgres_dsn(postgres_container))
    await sqlite.open()
    await postgres.open()
    try:
        await sqlite.migrate()
        await postgres.migrate()
        found = _differences(await _sqlite_catalog(sqlite), await _postgres_catalog(postgres))
        known = {f.split(":", 1)[0] for f in found} & _KNOWN_INDEX_DIFFERENCES
        assert [f for f in found if f.split(":", 1)[0] not in known] == []
        assert known == _KNOWN_INDEX_DIFFERENCES, "a known difference is gone: drop it"
        assert await sqlite.list_schema_versions() == await postgres.list_schema_versions()
    finally:
        await sqlite.close()
        await postgres.close()


async def test_the_ported_triggers_bump_the_graph_and_drop_an_items_comments(
    postgres_container: Any,
) -> None:
    cache = make_postgres_cache(await fresh_postgres_dsn(postgres_container))
    await cache.open()
    try:
        await cache.migrate()
        db = cache._db
        now = "2026-12-11T00:00:00+00:00"
        before = (await db.fetch_one("SELECT n FROM graph_version WHERE id = 1"))[0]  # type: ignore[index]
        await db.execute(
            "INSERT INTO items (id, source, title, created_at, updated_at) "
            "VALUES ('i1', 'local', 'Pay rent', ?, ?)",
            (now, now),
        )
        await db.execute(
            "INSERT INTO comments (id, target_kind, target_id, author_prefix, author_label, "
            "author_kind, body, created_at, updated_at) "
            "VALUES ('c1', 'item', 'i1', 'p', 'Person', 'person', 'hi', ?, ?)",
            (now, now),
        )
        await db.execute("DELETE FROM items WHERE id = 'i1'")
        after = (await db.fetch_one("SELECT n FROM graph_version WHERE id = 1"))[0]  # type: ignore[index]
        assert after == before + 2
        assert await db.fetch_all("SELECT id FROM comments") == []
    finally:
        await cache.close()


def test_an_index_or_default_on_one_backend_only_is_reported() -> None:
    def table(column_type: str, index: tuple[str, ...], default: str) -> Catalog:
        return {
            "t": {
                "columns": {"a": (column_type, False)},
                "pk": (),
                "unique": set(),
                "fk": set(),
                "index": {"idx_t_a": index},
                "default": {"a": default},
                "check": set(),
            }
        }

    assert _differences(table("TEXT", ("a",), "'x'"), table("text", ("a", "b"), "'y'")) == [
        "t index idx_t_a: SQLite ('a',) but Postgres ('a', 'b')",
        "t default a: SQLite 'x' but Postgres 'y'",
    ]


def test_a_check_on_one_backend_only_or_with_other_values_is_reported() -> None:
    mode = "mode TEXT CHECK (mode IN ('a', 'b'))"
    lite = {_check_key(b, {"mode", "flag"}) for b in _check_bodies(f"CREATE TABLE t ({mode})")}
    pg = {
        _check_key(b, {"mode", "flag"})
        for b in _check_bodies(
            "CHECK ((mode = ANY (ARRAY['a'::text, 'c'::text])))",
        )
    }
    assert _check_differences("t", lite, pg) == [
        "t check on ('mode',): SQLite ('a', 'b') but Postgres ('a', 'c')"
    ]
    flag = {_check_key(b, {"flag"}) for b in _check_bodies("CHECK ((flag = ANY (ARRAY[0, 1])))")}
    assert _check_differences("t", set(), flag) == []
    assert _check_differences("t", flag, set()) == [
        "t check on ('flag',): SQLite ('0', '1') but Postgres None"
    ]
