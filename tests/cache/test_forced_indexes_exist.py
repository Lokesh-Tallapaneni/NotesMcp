"""Every index a query forces with ``index_hint`` exists, so a rename fails here, not at runtime."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import SQLITE_CATALOG, make_cache

CACHE_SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "cache"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _forced() -> set[str]:
    return {
        name
        for py in CACHE_SRC.glob("*.py")
        for name in re.findall(r"index_hint\('(\w+)'\)", py.read_text(encoding="utf-8"))
    }


@SQLITE_CATALOG
async def test_every_forced_index_exists(cache: UnifiedCache) -> None:
    async with (
        cache.connect() as conn,
        conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'") as cur,
    ):
        present = {str(r["name"]) async for r in cur}
    assert _forced(), "the scan found no index_hint"
    assert _forced() <= present
