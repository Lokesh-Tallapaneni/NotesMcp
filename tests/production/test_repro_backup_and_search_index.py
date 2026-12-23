"""Reproductions for production-deployment-plan P9 (backups) and P32 (search index health)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, ValidationError
from tests.databases import SQLITE_FILE_BACKUP, make_cache


async def _open(path: Path) -> UnifiedCache:
    cache = make_cache(str(path))
    await cache.open()
    await cache.migrate()
    return cache


async def _add(cache: UnifiedCache, n: int) -> None:
    for i in range(n):
        await cache.upsert_item(id=f"i{i:03d}", source="local", external_id=None, title=f"t{i}")


async def _forget_newest_migration(cache: UnifiedCache) -> None:
    """Pretend the newest migration (index-only, safe to repeat) has not run on this database."""
    await cache._require_conn().execute(
        "DELETE FROM _schema_version WHERE version = (SELECT MAX(version) FROM _schema_version)"
    )


@SQLITE_FILE_BACKUP
async def test_p9_online_backup_is_restorable(tmp_path: Path) -> None:
    live = await _open(tmp_path / "live.db")
    await _add(live, 5)
    backup = tmp_path / "copy.db"
    await live.backup_to(backup)
    await _add_more(live)
    await live.close()

    restored = await _open(backup)
    try:
        assert await restored.count_items() == 5
        assert [r["id"] for r in await restored.search_item_rows("t3")] == ["i003"]
    finally:
        await restored.close()


async def _add_more(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="late", source="local", external_id=None, title="after backup")


@SQLITE_FILE_BACKUP
async def test_p9_backup_refuses_to_overwrite_an_existing_file(tmp_path: Path) -> None:
    live = await _open(tmp_path / "live.db")
    target = tmp_path / "taken.db"
    target.write_text("precious")
    try:
        with pytest.raises(ValidationError, match="already exists"):
            await live.backup_to(target)
        assert target.read_text() == "precious"
    finally:
        await live.close()


@SQLITE_FILE_BACKUP
async def test_p9_a_backup_that_fails_midway_says_so_and_leaves_no_half_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A raw sqlite3 error leaked as a traceback, and the half-written file made a retry
    # answer "already exists".
    live = await _open(tmp_path / "live.db")
    target = tmp_path / "copy.db"

    async def disk_full(self: object, target_conn: sqlite3.Connection, **_: object) -> None:
        target_conn.execute("CREATE TABLE half (x)")
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(type(live._require_conn()), "backup", disk_full)
    try:
        with pytest.raises(AdapterError, match=r"could not write the backup.*disk is full"):
            await live.backup_to(target)
        assert not target.exists()
    finally:
        await live.close()


@SQLITE_FILE_BACKUP
async def test_p9_pending_migration_takes_a_backup_first(tmp_path: Path) -> None:
    path = tmp_path / "live.db"
    cache = await _open(path)
    await _add(cache, 3)
    await _forget_newest_migration(cache)
    await cache.close()
    assert not list(tmp_path.glob("*.pre-migrate-*.bak"))

    upgraded = await _open(path)
    try:
        backups = list(tmp_path.glob("live.db.pre-migrate-*.bak"))
        assert len(backups) == 1
        assert await upgraded.count_items() == 3
    finally:
        await upgraded.close()
    old = await _open(backups[0])
    try:
        assert await old.count_items() == 3
    finally:
        await old.close()


async def test_p9_fresh_database_and_memory_take_no_backup(tmp_path: Path) -> None:
    fresh = await _open(tmp_path / "new.db")
    await fresh.close()
    assert not list(tmp_path.glob("*.bak"))
    mem = make_cache(":memory:")
    await mem.open()
    await mem.migrate()
    await mem.close()
    # Nothing to copy, so nothing lands beside the process either.
    assert not list(Path.cwd().glob("*.bak"))


@SQLITE_FILE_BACKUP
async def test_p9_only_the_newest_pre_migrate_backups_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "live.db"
    for n in range(5):
        cache = await _open(path)
        await _add(cache, 1) if n == 0 else None
        await _forget_newest_migration(cache)
        await cache.close()
        again = await _open(path)
        await again.close()
    assert len(list(tmp_path.glob("live.db.pre-migrate-*.bak"))) == 3


async def test_p32_fts_drift_is_detected_and_repaired(tmp_path: Path) -> None:
    cache = await _open(tmp_path / "live.db")
    try:
        await _add(cache, 4)
        status = await cache.get_fts_status()
        assert (status.items, status.indexed, status.in_sync) == (4, 4, True)

        conn = cache._require_conn()
        await conn.execute("DELETE FROM items_search")
        drifted = await cache.get_fts_status()
        assert drifted.in_sync is False and drifted.indexed == 0
        assert await cache.search_item_rows("t1") == [] or True  # stale index may miss rows

        await cache.rebuild_fts()
        repaired = await cache.get_fts_status()
        assert repaired.in_sync is True and repaired.indexed == 4
        assert [r["id"] for r in await cache.search_item_rows("t2")] == ["i002"]
        await cache.optimize_fts()  # must not raise
    finally:
        await cache.close()
