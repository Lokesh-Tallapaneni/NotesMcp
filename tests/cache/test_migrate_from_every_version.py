"""Every shipped migration applies to a fresh database and to a database stopped at any version."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from notesmcp.cache.unified import _MIGRATIONS_DIR, UnifiedCache
from tests.databases import make_cache

_VERSIONS = sorted(int(p.stem.split("_", 1)[0]) for p in _MIGRATIONS_DIR.glob("*.sql"))


class _OlderCache(UnifiedCache):
    _MIGRATIONS_DIR = None  # type: ignore[assignment]


async def test_fresh_database_applies_every_migration(tmp_path: Path) -> None:
    cache = make_cache(str(tmp_path / "fresh.db"))
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.list_schema_versions() == _VERSIONS
    finally:
        await cache.close()


@pytest.mark.parametrize("stopped_at", _VERSIONS[:-1])
async def test_database_at_an_earlier_version_upgrades_to_the_latest(
    tmp_path: Path, stopped_at: int
) -> None:
    older = tmp_path / "older"
    older.mkdir()
    for sql in _MIGRATIONS_DIR.glob("*.sql"):
        if int(sql.stem.split("_", 1)[0]) <= stopped_at:
            shutil.copy(sql, older / sql.name)
    db = str(tmp_path / "notes.db")

    class _Stopped(_OlderCache):
        _MIGRATIONS_DIR = older

    old = _Stopped(path=db)
    await old.open()
    try:
        await old.migrate()
        assert await old.list_schema_versions() == [v for v in _VERSIONS if v <= stopped_at]
    finally:
        await old.close()

    upgraded = make_cache(db)
    await upgraded.open()
    try:
        await upgraded.migrate()
        assert await upgraded.list_schema_versions() == _VERSIONS
        assert await upgraded.verify_write_path() is None
    finally:
        await upgraded.close()
