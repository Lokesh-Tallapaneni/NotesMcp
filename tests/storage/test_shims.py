"""SQL functions the cache calls by name exist on every backend and agree (WP9, US-8).

SQLite has ``julianday``, ``json_extract``, ``instr`` and ``group_concat`` built in and gets
``local_strftime`` and ``ulower`` from the driver; Postgres gets all of them from its baseline.
"""

from __future__ import annotations

import pytest

from notesmcp.storage.contract import Database


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("julianday('2026-03-29T00:30:00+00:00') - julianday('2026-03-28T00:30:00Z')", 1.0),
        # A value without an offset is UTC on every backend, whatever the session's zone.
        ("julianday('2026-03-29') - julianday('2026-03-28T00:00:00Z')", 1.0),
        ("julianday('2026-03-29T06:00:00') - julianday('2026-03-29T00:00:00+00:00')", 0.25),
        ("julianday('2026-03-29 06:00:00+05:30') - julianday('2026-03-29T00:30:00Z')", 0.0),
        ("julianday('soon')", None),
        ('json_extract(\'{"a": {"b": "x"}}\', \'$.a.b\')', "x"),
        ("CAST(json_extract('{\"a\": 2.5}', '$.a') AS REAL)", 2.5),
        ("json_valid('{\"a\": 1}')", 1),
        ("json_valid('not json')", 0),
        ("instr('Hello', 'll')", 3),
        ("instr('Hello', 'z')", 0),
        ("ulower('ÉCOLE Straße')", "école straße"),
        ("local_strftime('2026-03-29T00:30:00Z', '%Y-%m-%d', 'Europe/London')", "2026-03-29"),
        ("local_strftime('2026-03-29T01:30:00Z', '%Y-%m-%d %H', 'Europe/London')", "2026-03-29 02"),
        ("local_strftime('2026-03-29T01:30:00Z', '%Y-%m', 'Europe/London')", "2026-03"),
        ("local_strftime('2026-01-01T12:00:00Z', '%G-W%V', 'UTC')", "2026-W01"),
        ("local_strftime(NULL, '%Y-%m', 'UTC')", None),
    ],
)
async def test_a_shimmed_function_gives_the_same_answer(
    database: Database, expr: str, expected: object
) -> None:
    row = await database.fetch_one(f"SELECT {expr} AS v")
    assert row is not None
    assert row["v"] == expected


async def test_group_concat_joins_with_the_separator(database: Database) -> None:
    await database.executemany("INSERT INTO t (id) VALUES (?)", [("a",), ("b",)])
    row = await database.fetch_one(
        "SELECT group_concat(id, ' ') AS v FROM (SELECT id FROM t ORDER BY id) AS s"
    )
    assert row is not None
    assert row["v"] == "a b"


async def test_julianday_is_indexable_and_ignores_the_session_zone(database: Database) -> None:
    """Postgres can index julianday(due_at) only if its answer never depends on the session."""
    if database.backend.value != "postgres":
        pytest.skip("SQLite's julianday is built in and already indexable")
    sql = "SELECT provolatile AS v FROM pg_proc WHERE proname = 'julianday'"
    row = await database.fetch_one(sql)
    assert row is not None and row["v"] == "i"
    async with database.transaction(commit=False) as db:
        await db.execute("SET LOCAL TimeZone = 'Asia/Kolkata'")
        row = await db.fetch_one("SELECT julianday('2026-03-29') - 2461128.5 AS v")
    assert row is not None and row["v"] == 0.0
