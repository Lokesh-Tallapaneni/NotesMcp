"""Tests for the shared SqliteCacheBase open/migrate/schema_versions surface."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import pytest

from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.core.errors import AdapterError

pytestmark = pytest.mark.asyncio


def _write_migration(dir_path: Path, version: int, sql: str) -> None:
    dir_path.mkdir(parents=True, exist_ok=True)
    (dir_path / f"{version:04d}_test.sql").write_text(sql, encoding="utf-8")


def _make_subclass(migrations_dir: Path, backend: str = "fakebackend") -> type[SqliteCacheBase]:
    class _TestCache(SqliteCacheBase):
        _BACKEND: ClassVar[str] = backend
        _MIGRATIONS_DIR: ClassVar[Path] = migrations_dir

    return _TestCache


async def test_migrate_empty_dir_creates_schema_version_table(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    cache = _make_subclass(migrations)(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == []
    finally:
        await cache.close()


async def test_migrate_idempotent_when_run_twice_applies_each_version_once(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER PRIMARY KEY);")
    _write_migration(migrations, 2, "CREATE TABLE t2 (id INTEGER PRIMARY KEY);")
    cache = _make_subclass(migrations)(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1, 2]
        await cache.migrate()
        assert await cache.schema_versions() == [1, 2]
    finally:
        await cache.close()


async def test_require_conn_raises_AdapterError_when_closed_with_backend_name(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    cache = _make_subclass(migrations, backend="custombackend")(path=tmp_path / "db.sqlite")
    with pytest.raises(AdapterError) as exc:
        cache._require_conn()
    assert "custombackend" in str(exc.value)
    assert "cache not opened" in str(exc.value)


async def test_schema_versions_returns_sorted_applied_versions(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 3, "CREATE TABLE t3 (id INTEGER);")
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER);")
    _write_migration(migrations, 2, "CREATE TABLE t2 (id INTEGER);")
    cache = _make_subclass(migrations)(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1, 2, 3]
    finally:
        await cache.close()


async def test_subclass_BACKEND_propagates_into_AdapterError_message(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "this is not valid sql;;;")
    cache = _make_subclass(migrations, backend="my_backend")(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        with pytest.raises(AdapterError) as exc:
            await cache.migrate()
        assert "my_backend" in str(exc.value)
        assert "migration 1 failed" in str(exc.value)
    finally:
        await cache.close()


async def test_run_migration_sql_hook_is_invoked_per_version(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER);")
    _write_migration(migrations, 2, "-- special marker, base would fail on this without hook")
    seen: list[tuple[int, str]] = []

    class _HookedCache(SqliteCacheBase):
        _BACKEND: ClassVar[str] = "hooked"
        _MIGRATIONS_DIR: ClassVar[Path] = migrations

        async def _run_migration_sql(self, version: int, sql: str) -> None:
            seen.append((version, sql))
            if version == 2:
                return
            await super()._run_migration_sql(version, sql)

    cache = _HookedCache(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert [v for v, _ in seen] == [1, 2]
        assert await cache.schema_versions() == [1, 2]
    finally:
        await cache.close()
