"""Copy every table from one database to another and check the counts (``notesmcp db copy``).

Works on the ``Database`` contract, so SQLite to Postgres and back are the same code. Tables go
parents first, each in one target transaction, in batches; a column that points at its own table
(an item's parent) is filled in after the table's rows are in, so row order never matters.
Derived data (the search index, the graph counter) is rebuilt on the target, not copied.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from notesmcp.core.errors import AdapterError, ConfigError, ValidationError
from notesmcp.storage.contract import Backend, Database, Row

logger = logging.getLogger(__name__)

BATCH_ROWS = 1_000
# Rebuilt or kept by the target itself; never copied.
DERIVED_TABLES = frozenset({"graph_version", "_schema_version", "record_search_text"})
_SEARCH_TABLE = re.compile(r"^items_search")
_JSON_COLUMN = re.compile(r"^(raw_payload|payload|\w+_json)$")


def is_json_column(name: str) -> bool:
    """Columns that hold JSON text by this schema's naming (``raw_payload``, ``*_json``)."""
    return bool(_JSON_COLUMN.match(name))


@dataclass(frozen=True, slots=True)
class CopyReport:
    """Rows per table on each side, and the rows whose JSON text does not parse."""

    tables: list[tuple[str, int, int]]
    invalid_json: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(source == target for _, source, target in self.tables)


@dataclass(frozen=True, slots=True)
class _Table:
    name: str
    columns: tuple[str, ...]
    key: tuple[str, ...]
    parents: frozenset[str]
    self_refs: tuple[str, ...]
    identity: str | None
    text_columns: frozenset[str]


async def copy_database(
    source: Database,
    target: Database,
    *,
    force: bool,
    confirm: Callable[[int], bool],
    on_table: Callable[[str, int], None] | None = None,
) -> CopyReport:
    """Copy ``source`` into ``target`` (both open and migrated) and count both sides.

    A target holding rows is refused unless ``force``, and then replaced only after ``confirm``
    agrees to the number of rows it would delete. ``on_table`` hears each table as it is done.

    The target changes in one transaction (each table a savepoint in it): a copy that fails or is
    stopped part way leaves the target as it was, never emptied and half filled.
    """
    await _require_same_schema(source, target)
    tables = _in_parent_order(await _catalog(target))
    await _require_same_columns(source, tables)
    held = await _rows_held(target, tables)
    if held and not force:
        raise ValidationError(
            field="target",
            reason=f"The target already holds {held} row{'s' if held != 1 else ''}. Pass "
            "--force to replace what it holds.",
        )
    if held and not confirm(held):
        raise ValidationError(field="target", reason="Copy cancelled; the target is unchanged.")
    async with source.read_snapshot() as snapshot:
        invalid = await _invalid_json(snapshot, tables)
        for name, key in invalid:
            logger.warning("copy_invalid_json", extra={"table": name, "key": key})
        async with target.transaction():
            if held:
                await _empty(target, tables)
            for table in tables:
                copied = await _copy_table(snapshot, target, table)
                if on_table is not None:
                    on_table(table.name, copied)
            await _reset_identities(target, tables)
            await target.search.rebuild()
        counts = [
            (table.name, await _count(snapshot, table.name), await _count(target, table.name))
            for table in tables
        ]
    return CopyReport(tables=counts, invalid_json=invalid)


async def _schema_version(db: Database) -> int:
    row = await db.fetch_one("SELECT MAX(version) FROM _schema_version")
    return int(row[0]) if row and row[0] is not None else 0


async def _require_same_schema(source: Database, target: Database) -> None:
    have, want = await _schema_version(source), await _schema_version(target)
    if have != want:
        raise ConfigError(
            f"the source database is at schema {have} and the target at schema {want}; start "
            "this version of NotesMCP on the source once so it upgrades, then copy again"
        )


async def _catalog(db: Database) -> list[_Table]:
    if db.backend is Backend.SQLITE:
        return await _sqlite_catalog(db)
    return await _postgres_catalog(db)


def _copied(name: str) -> bool:
    return name not in DERIVED_TABLES and not _SEARCH_TABLE.match(name)


async def _sqlite_catalog(db: Database) -> list[_Table]:
    names = await db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    )
    tables = []
    for name in [str(r[0]) for r in names]:
        if not _copied(name):
            continue
        cols = await db.fetch_all("SELECT name, pk FROM pragma_table_info(?) ORDER BY cid", (name,))
        fks = await db.fetch_all('SELECT "from", "table" FROM pragma_foreign_key_list(?)', (name,))
        columns = tuple(str(c["name"]) for c in cols)
        key = tuple(str(c["name"]) for c in sorted((c for c in cols if c["pk"]), key=_pk_order))
        tables.append(
            _Table(
                name=name,
                columns=columns,
                key=key or columns,
                parents=frozenset(str(f[1]) for f in fks if f[1] != name),
                self_refs=tuple(str(f[0]) for f in fks if f[1] == name),
                identity=None,
                text_columns=frozenset(),
            )
        )
    return tables


def _pk_order(column: Any) -> int:
    return int(column["pk"])


async def _postgres_catalog(db: Database) -> list[_Table]:
    names = await db.fetch_all(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' ORDER BY table_name"
    )
    tables = []
    for name in [str(r[0]) for r in names]:
        if not _copied(name):
            continue
        cols = await db.fetch_all(
            "SELECT column_name, data_type, is_identity FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ? ORDER BY ordinal_position",
            (name,),
        )
        key = await db.fetch_all(
            "SELECT a.attname FROM pg_index i "
            "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
            "WHERE i.indrelid = CAST(? AS regclass) AND i.indisprimary "
            "ORDER BY array_position(CAST(i.indkey AS int2[]), a.attnum)",
            (name,),
        )
        fks = await db.fetch_all(
            "SELECT a.attname, CAST(c.confrelid AS regclass)::text FROM pg_constraint c "
            "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey) "
            "WHERE c.conrelid = CAST(? AS regclass) AND c.contype = 'f'",
            (name,),
        )
        columns = tuple(str(c[0]) for c in cols)
        identity = next((str(c[0]) for c in cols if c[2] == "YES"), None)
        tables.append(
            _Table(
                name=name,
                columns=columns,
                key=tuple(str(k[0]) for k in key) or columns,
                parents=frozenset(str(f[1]) for f in fks if f[1] != name),
                self_refs=tuple(str(f[0]) for f in fks if f[1] == name),
                identity=identity,
                text_columns=frozenset(str(c[0]) for c in cols if c[1] == "text"),
            )
        )
    return tables


def _in_parent_order(tables: list[_Table]) -> list[_Table]:
    """Each table after every table it points at; a loop between two tables cannot be copied."""
    by_name = {t.name: t for t in tables}
    ordered: list[_Table] = []
    placed: set[str] = set()
    pending = sorted(by_name)
    while pending:
        ready = [n for n in pending if by_name[n].parents & by_name.keys() <= placed]
        if not ready:
            raise AdapterError(
                backend="copy",
                message=f"tables point at each other and cannot be ordered: {', '.join(pending)}",
            )
        for name in ready:
            ordered.append(by_name[name])
            placed.add(name)
        pending = [n for n in pending if n not in placed]
    return ordered


async def _require_same_columns(source: Database, tables: Sequence[_Table]) -> None:
    by_name = {t.name: t for t in await _catalog(source)}
    for table in tables:
        have = by_name.get(table.name)
        if have is None or set(have.columns) != set(table.columns):
            raise ConfigError(
                f"the source and target disagree on table {table.name}; both must be at the "
                "same schema"
            )


async def _rows_held(db: Database, tables: Sequence[_Table]) -> int:
    return sum([await _count(db, t.name) for t in tables])


async def _count(db: Database, table: str) -> int:
    row = await db.fetch_one(f"SELECT COUNT(*) FROM {table}")
    return int(row[0]) if row else 0


async def _empty(target: Database, tables: Sequence[_Table]) -> None:
    async with target.transaction() as db:
        for table in reversed(tables):
            for column in table.self_refs:
                await db.execute(f"UPDATE {table.name} SET {column} = NULL")
            await db.execute(f"DELETE FROM {table.name}")


async def _invalid_json(source: Database, tables: Sequence[_Table]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for table in tables:
        json_columns = [c for c in table.columns if is_json_column(c)]
        if not json_columns:
            continue
        sql = (
            f"SELECT {', '.join(table.key)}, {', '.join(json_columns)} FROM {table.name} "
            f"ORDER BY {', '.join(table.key)}"
        )
        width = len(table.key)
        async for row in source.stream(sql):
            values = _values(row, width + len(json_columns))
            if any(not _parses(v) for v in values[width:]):
                found.append((table.name, "/".join(str(v) for v in values[:width])))
    return found


def _values(row: Row, width: int) -> tuple[Any, ...]:
    return tuple(row[i] for i in range(width))


def _parses(value: Any) -> bool:
    if value is None:
        return True
    try:
        json.loads(value)
    except (TypeError, ValueError):
        return False
    return True


async def _copy_table(source: Database, target: Database, table: _Table) -> int:
    columns = ", ".join(table.columns)
    marks = ", ".join("?" for _ in table.columns)
    overriding = " OVERRIDING SYSTEM VALUE" if table.identity else ""
    insert = f"INSERT INTO {table.name} ({columns}){overriding} VALUES ({marks})"
    late = [table.columns.index(c) for c in table.self_refs]
    shape = _shaper(table)
    pointers: list[tuple[Any, ...]] = []
    batch: list[tuple[Any, ...]] = []
    copied = 0
    async with target.transaction() as db:
        async for row in source.stream(
            f"SELECT {columns} FROM {table.name} ORDER BY {', '.join(table.key)}"
        ):
            values = shape(_values(row, len(table.columns)))
            if late and any(values[i] is not None for i in late):
                pointers.append(values)
                values = tuple(None if i in late else v for i, v in enumerate(values))
            batch.append(values)
            copied += 1
            if len(batch) >= BATCH_ROWS:
                await db.executemany(insert, batch)
                batch = []
        if batch:
            await db.executemany(insert, batch)
        await _fill_self_refs(db, table, pointers)
    return copied


async def _fill_self_refs(db: Database, table: _Table, rows: list[tuple[Any, ...]]) -> None:
    if not rows:
        return
    key_at = [table.columns.index(k) for k in table.key]
    where = " AND ".join(f"{k} = ?" for k in table.key)
    for column in table.self_refs:
        at = table.columns.index(column)
        updates = [(r[at], *(r[i] for i in key_at)) for r in rows if r[at] is not None]
        if updates:
            await db.executemany(f"UPDATE {table.name} SET {column} = ? WHERE {where}", updates)


def _shaper(table: _Table) -> Callable[[tuple[Any, ...]], tuple[Any, ...]]:
    """Values as the target column takes them: SQLite may hold a number in a TEXT column."""
    text_at = [i for i, c in enumerate(table.columns) if c in table.text_columns]
    if not text_at:
        return _bytes_as_bytes

    def shape(values: tuple[Any, ...]) -> tuple[Any, ...]:
        out = list(_bytes_as_bytes(values))
        for i in text_at:
            if out[i] is not None and not isinstance(out[i], str):
                out[i] = str(out[i])
        return tuple(out)

    return shape


def _bytes_as_bytes(values: tuple[Any, ...]) -> tuple[Any, ...]:
    return tuple(bytes(v) if isinstance(v, memoryview) else v for v in values)


async def _reset_identities(target: Database, tables: Sequence[_Table]) -> None:
    """Postgres hands out the next identity after the copied ones (SQLite follows by itself)."""
    for table in tables:
        if table.identity is None:
            continue
        await target.execute(
            f"SELECT setval(pg_get_serial_sequence(?, ?), "
            f"COALESCE((SELECT MAX({table.identity}) FROM {table.name}), 0) + 1, false)",
            (table.name, table.identity),
        )


__all__ = ["BATCH_ROWS", "DERIVED_TABLES", "CopyReport", "copy_database", "is_json_column"]
