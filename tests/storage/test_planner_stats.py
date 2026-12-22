"""SQLite's planner gets statistics from a job and before the database closes (PERF-007)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from notesmcp.storage.sqlite.driver import SqliteDatabase

pytestmark = pytest.mark.sqlite_only(reason="statistics are SQLite's sqlite_stat1 table")


async def _indexed_table(db: SqliteDatabase) -> None:
    async with db.transaction():
        await db.run_script("CREATE TABLE t (a INTEGER, b TEXT); CREATE INDEX t_a ON t (a)")
        await db.executemany(
            "INSERT INTO t (a, b) VALUES (?, ?)", [(i % 7, "x") for i in range(50)]
        )


def _stats(path: Path) -> list[tuple[str, str]]:
    with sqlite3.connect(path) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'sqlite_stat1'").fetchone():
            return []
        return [(r[0], r[1]) for r in conn.execute("SELECT tbl, idx FROM sqlite_stat1")]


@pytest.mark.skipif(sqlite3.sqlite_version_info < (3, 46), reason="optimize's all-tables bit")
async def test_refreshing_the_stats_analyzes_tables_no_query_touched(tmp_path: Path) -> None:
    db = SqliteDatabase(tmp_path / "notes.db")
    await db.open()
    try:
        await _indexed_table(db)
        async with db.transaction():
            await db.refresh_planner_stats()
        assert ("t", "t_a") in _stats(tmp_path / "notes.db")
    finally:
        await db.close()


async def test_closing_analyzes_the_tables_this_process_queried(tmp_path: Path) -> None:
    db = SqliteDatabase(tmp_path / "notes.db")
    await db.open()
    await _indexed_table(db)
    async with db.transaction():
        await db.fetch_all("SELECT b FROM t WHERE a = ?", (3,))
    await db.close()
    assert ("t", "t_a") in _stats(tmp_path / "notes.db")
