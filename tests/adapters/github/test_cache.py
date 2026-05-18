from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from notesmcp.adapters.github.cache import _Cache


@pytest_asyncio.fixture
async def cache(tmp_path: Path) -> AsyncIterator[_Cache]:
    c = _Cache(path=tmp_path / "gh.db")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_open_creates_file(tmp_path: Path) -> None:
    db = tmp_path / "gh.db"
    c = _Cache(path=db)
    await c.open()
    await c.migrate()
    assert db.exists()
    await c.close()


async def test_schema_version_one(cache: _Cache) -> None:
    assert await cache.schema_versions() == [1]


async def test_migrate_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "gh.db"
    c = _Cache(path=db)
    await c.open()
    await c.migrate()
    await c.close()
    c2 = _Cache(path=db)
    await c2.open()
    await c2.migrate()
    assert await c2.schema_versions() == [1]
    await c2.close()
