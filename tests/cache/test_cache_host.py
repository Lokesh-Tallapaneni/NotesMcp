"""The cache host's open, migrate and list_schema_versions, on a SQLite database."""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

import aiosqlite
import pytest

from notesmcp.cache._host import CacheBase
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.storage.sqlite.driver import SqliteDatabase

pytestmark = pytest.mark.asyncio


def _write_migration(dir_path: Path, version: int, sql: str) -> None:
    dir_path.mkdir(parents=True, exist_ok=True)
    (dir_path / f"{version:04d}_test.sql").write_text(sql, encoding="utf-8")


def _open(cls: type[CacheBase], path: Path, **driver: Any) -> CacheBase:
    database = SqliteDatabase(
        path, label=cls._BACKEND, not_open_message="cache not opened", **driver
    )
    return cls(database=database)


def _make_subclass(migrations_dir: Path, backend: str = "fakebackend") -> type[CacheBase]:
    class _TestCache(CacheBase):
        _BACKEND: ClassVar[str] = backend
        _MIGRATIONS_DIR: ClassVar[Path] = migrations_dir

    return _TestCache


async def test_migrate_empty_dir_creates_schema_version_table(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    cache = _open(_make_subclass(migrations), tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.list_schema_versions() == []
    finally:
        await cache.close()


async def test_migrate_idempotent_when_run_twice_applies_each_version_once(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER PRIMARY KEY);")
    _write_migration(migrations, 2, "CREATE TABLE t2 (id INTEGER PRIMARY KEY);")
    cache = _open(_make_subclass(migrations), tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.list_schema_versions() == [1, 2]
        await cache.migrate()
        assert await cache.list_schema_versions() == [1, 2]
    finally:
        await cache.close()


async def test_require_conn_raises_AdapterError_when_closed_with_backend_name(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    cache = _open(_make_subclass(migrations, backend="custombackend"), tmp_path / "db.sqlite")
    with pytest.raises(AdapterError) as exc:
        cache._require_conn()
    assert "custombackend" in str(exc.value)
    assert "cache not opened" in str(exc.value)


async def test_schema_versions_returns_sorted_applied_versions(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 3, "CREATE TABLE t3 (id INTEGER);")
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER);")
    _write_migration(migrations, 2, "CREATE TABLE t2 (id INTEGER);")
    cache = _open(_make_subclass(migrations), tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.list_schema_versions() == [1, 2, 3]
    finally:
        await cache.close()


async def test_subclass_BACKEND_propagates_into_AdapterError_message(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "this is not valid sql;;;")
    cache = _open(_make_subclass(migrations, backend="my_backend"), tmp_path / "db.sqlite")
    await cache.open()
    try:
        with pytest.raises(AdapterError) as exc:
            await cache.migrate()
        assert "my_backend" in str(exc.value)
        assert "migration 1 failed" in str(exc.value)
    finally:
        await cache.close()


async def _columns(cache: CacheBase, table: str) -> list[str]:
    async with cache._require_conn().execute(f"PRAGMA table_info({table})") as cur:
        return [row[1] async for row in cur]


async def test_failure_after_script_before_version_row_leaves_db_as_before(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t (id INTEGER PRIMARY KEY);")
    _write_migration(
        migrations, 2, "ALTER TABLE t ADD COLUMN a TEXT;\nALTER TABLE t ADD COLUMN b TEXT;"
    )
    fail = {"on": True}

    class _CrashingCache(CacheBase):
        _BACKEND: ClassVar[str] = "crashing"
        _MIGRATIONS_DIR: ClassVar[Path] = migrations

        async def _run_migration_sql(self, version: int, sql: str) -> None:
            await super()._run_migration_sql(version, sql)
            if version == 2 and fail["on"]:
                raise AdapterError(backend="crashing", message="disk I/O error")

    cache = _open(_CrashingCache, tmp_path / "db.sqlite")
    await cache.open()
    try:
        with pytest.raises(AdapterError, match="migration 2 failed"):
            await cache.migrate()
        assert await cache.list_schema_versions() == [1]
        assert await _columns(cache, "t") == ["id"]
        fail["on"] = False
        await cache.migrate()
        assert await cache.list_schema_versions() == [1, 2]
        assert await _columns(cache, "t") == ["id", "a", "b"]
    finally:
        await cache.close()


async def test_failure_in_the_middle_of_a_multi_statement_script_rolls_it_back(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t (id INTEGER PRIMARY KEY);")
    _write_migration(
        migrations,
        2,
        "ALTER TABLE t ADD COLUMN a TEXT;\nSELECT fail_once();\nALTER TABLE t ADD COLUMN b TEXT;\n",
    )
    calls = {"n": 0}

    def fail_once() -> int:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("boom")
        return 0

    class _FailOnceCache(CacheBase):
        _BACKEND: ClassVar[str] = "failonce"
        _MIGRATIONS_DIR: ClassVar[Path] = migrations

    async def register(conn: aiosqlite.Connection) -> None:
        await conn.create_function("fail_once", 0, fail_once)

    cache = _open(_FailOnceCache, tmp_path / "db.sqlite", on_connect=register)
    await cache.open()
    try:
        with pytest.raises(AdapterError, match="migration 2 failed"):
            await cache.migrate()
        assert await cache.list_schema_versions() == [1]
        assert await _columns(cache, "t") == ["id"]
        await cache.migrate()
        assert await cache.list_schema_versions() == [1, 2]
        assert await _columns(cache, "t") == ["id", "a", "b"]
    finally:
        await cache.close()


async def test_trigger_bodies_and_explicit_transactions_in_a_script_apply(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(
        migrations,
        1,
        "-- leading comment; with a semicolon\n"
        "BEGIN;\n"
        "CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER);\n"
        "CREATE TABLE log (id INTEGER);\n"
        "CREATE TRIGGER t_ai AFTER INSERT ON t BEGIN\n"
        "  INSERT INTO log VALUES (new.id);\n"
        "  UPDATE t SET n = 1 WHERE id = new.id;\n"
        "END;\n"
        "COMMIT;\n",
    )
    cache = _open(_make_subclass(migrations), tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        conn = cache._require_conn()
        await conn.execute("INSERT INTO t (id) VALUES (7)")
        async with conn.execute("SELECT id FROM log") as cur:
            assert [row[0] async for row in cur] == [7]
        assert await cache.list_schema_versions() == [1]
    finally:
        await cache.close()


async def test_run_migration_sql_hook_is_invoked_per_version(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER);")
    _write_migration(migrations, 2, "-- special marker, base would fail on this without hook")
    seen: list[tuple[int, str]] = []

    class _HookedCache(CacheBase):
        _BACKEND: ClassVar[str] = "hooked"
        _MIGRATIONS_DIR: ClassVar[Path] = migrations

        async def _run_migration_sql(self, version: int, sql: str) -> None:
            seen.append((version, sql))
            if version == 2:
                return
            await super()._run_migration_sql(version, sql)

    cache = _open(_HookedCache, tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert [v for v, _ in seen] == [1, 2]
        assert await cache.list_schema_versions() == [1, 2]
    finally:
        await cache.close()


async def test_a_failed_upgrade_names_the_backup_made_before_it(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t (id INTEGER PRIMARY KEY);")

    class _UpgradeCache(CacheBase):
        _BACKEND: ClassVar[str] = "upgrade"
        _MIGRATIONS_DIR: ClassVar[Path] = migrations

        async def _run_migration_sql(self, version: int, sql: str) -> None:
            await super()._run_migration_sql(version, sql)
            if version == 2:
                raise AdapterError(backend="upgrade", message="no such column: z")

    db = tmp_path / "db.sqlite"
    cache = _open(_UpgradeCache, db)
    await cache.open()
    try:
        await cache.migrate()
        _write_migration(migrations, 2, "ALTER TABLE t ADD COLUMN a TEXT;")
        with pytest.raises(AdapterError) as exc:
            await cache.migrate()
        (backup,) = tmp_path.glob("db.sqlite.pre-migrate-v2-*.bak")
        message = str(exc.value)
        assert "migration 2 failed: no such column: z" in message
        assert f"Your data from before the upgrade is in {backup}" in message
        assert await cache.list_schema_versions() == [1]
    finally:
        await cache.close()


async def test_a_second_process_skips_the_upgrade_the_first_one_applied(tmp_path: Path) -> None:
    """Two processes on one SQLite file (stdio beside --web) both see version 2 pending; the
    second waits for the write lock while the first applies it, and must not run it again."""
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t (id INTEGER PRIMARY KEY);")
    cls = _make_subclass(migrations)
    path = tmp_path / "db.sqlite"
    first, second_db = (
        _open(cls, path),
        SqliteDatabase(path, label=cls._BACKEND, not_open_message="cache not opened"),
    )
    second = cls(database=second_db)
    await first.open()
    await second.open()
    try:
        await first.migrate()
        _write_migration(migrations, 2, "ALTER TABLE t ADD COLUMN a TEXT;")
        backup = second_db.backup_before_migrate

        async def first_upgrades_meanwhile(version: int) -> str | None:
            # The second has read its pending list; the first finishes the upgrade now.
            await first.migrate()
            return await backup(version)

        second_db.backup_before_migrate = first_upgrades_meanwhile  # type: ignore[method-assign]
        await second.migrate()
        assert await second.list_schema_versions() == [1, 2]
    finally:
        await first.close()
        await second.close()


async def test_an_older_process_refuses_a_database_a_newer_one_upgraded_meanwhile(
    tmp_path: Path,
) -> None:
    """It read version 2 pending; while it waited, a newer NotesMCP applied 2 and 3. Skipping 2
    as done would leave it running on a schema it does not know."""
    older_dir, newer_dir = tmp_path / "older", tmp_path / "newer"
    for folder in (older_dir, newer_dir):
        _write_migration(folder, 1, "CREATE TABLE t (id INTEGER PRIMARY KEY);")
        _write_migration(folder, 2, "ALTER TABLE t ADD COLUMN a TEXT;")
    _write_migration(newer_dir, 3, "ALTER TABLE t ADD COLUMN b TEXT;")
    path = tmp_path / "db.sqlite"
    older_cls, newer_cls = _make_subclass(older_dir), _make_subclass(newer_dir)
    older_db = SqliteDatabase(path, label=older_cls._BACKEND, not_open_message="cache not opened")
    older, newer = older_cls(database=older_db), _open(newer_cls, path)
    await older.open()
    await newer.open()
    try:
        await _apply_first(older)
        backup = older_db.backup_before_migrate

        async def newer_upgrades_meanwhile(version: int) -> str | None:
            await newer.migrate()
            return await backup(version)

        older_db.backup_before_migrate = newer_upgrades_meanwhile  # type: ignore[method-assign]
        with pytest.raises(ConfigError, match="schema version 3, newer than this NotesMCP"):
            await older.migrate()
    finally:
        await older.close()
        await newer.close()


async def _apply_first(cache: CacheBase) -> None:
    """Bring the database to version 1 only, as an install from before version 2 left it."""
    await cache._db.execute(
        "CREATE TABLE IF NOT EXISTS _schema_version "
        "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    await cache._db.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    await cache._db.execute("INSERT INTO _schema_version VALUES (1, '2026-12-01T00:00:00+00:00')")


_PARENT_AND_CHILD = (
    "CREATE TABLE parent (id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('a')));"
    "CREATE TABLE child (id TEXT PRIMARY KEY,"
    " parent_id TEXT NOT NULL REFERENCES parent(id) ON DELETE CASCADE);"
    "INSERT INTO parent VALUES ('p1', 'a');"
    "INSERT INTO child VALUES ('c1', 'p1');"
)


async def test_a_rebuild_migration_keeps_the_rebuilt_tables_children(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, _PARENT_AND_CHILD)
    _write_migration(
        migrations,
        2,
        "-- rebuild\n"
        "CREATE TABLE parent_new (id TEXT PRIMARY KEY, kind TEXT NOT NULL"
        " CHECK (kind IN ('a', 'b')));"
        "INSERT INTO parent_new SELECT * FROM parent;"
        "DROP TABLE parent;"
        "ALTER TABLE parent_new RENAME TO parent;",
    )
    cache = _open(_make_subclass(migrations), tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert [r[0] for r in await cache._db.fetch_all("SELECT id FROM child")] == ["c1"]
        # Foreign keys are back on once the rebuild is done.
        assert (await cache._db.fetch_one("PRAGMA foreign_keys"))[0] == 1  # type: ignore[index]
    finally:
        await cache.close()


async def test_a_rebuild_that_leaves_a_dangling_reference_is_refused(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, _PARENT_AND_CHILD)
    _write_migration(migrations, 2, "-- rebuild\nDELETE FROM parent;")
    cache = _open(_make_subclass(migrations), tmp_path / "db.sqlite")
    await cache.open()
    try:
        with pytest.raises(AdapterError, match="pointing at nothing in child"):
            await cache.migrate()
        assert await cache.list_schema_versions() == [1]
        assert [r[0] for r in await cache._db.fetch_all("SELECT id FROM parent")] == ["p1"]
    finally:
        await cache.close()
