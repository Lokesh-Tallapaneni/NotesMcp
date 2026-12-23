"""Regression: pre-source-schema items/projects tables must align cleanly.

Older single-source NotesMCP DBs created `items` and `projects` without the
unified-source columns. Later `CREATE TABLE IF NOT EXISTS` migrations skipped
those tables, leaving them column-short. The first downstream migration that
referenced `source` (0006 github recache) then aborted startup.
"""

from __future__ import annotations

from pathlib import Path

import aiosqlite
import pytest

from tests.databases import make_cache
from tests.legacy_standalone_db import make_standalone_app_database

pytestmark = pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)


async def _seed_legacy_unified_tables(path: str) -> None:
    """Mirror the real pre-source-schema shape we found in the wild."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE items (
              id            TEXT PRIMARY KEY,
              title         TEXT NOT NULL,
              body          TEXT NOT NULL DEFAULT '',
              is_task       INTEGER NOT NULL DEFAULT 0,
              done          INTEGER NOT NULL DEFAULT 0,
              done_at       TEXT,
              due_at        TEXT,
              snoozed_until TEXT,
              project_id    TEXT,
              created_at    TEXT NOT NULL,
              updated_at    TEXT NOT NULL,
              archived      INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE projects (
              id          TEXT PRIMARY KEY,
              name        TEXT NOT NULL,
              parent_id   TEXT,
              archived    INTEGER NOT NULL DEFAULT 0,
              created_at  TEXT NOT NULL,
              updated_at  TEXT NOT NULL
            );
            INSERT INTO items (id, title, created_at, updated_at)
            VALUES
              ('i1', 'note one',  '2026-01-01', '2026-01-02'),
              ('i2', 'note two',  '2026-01-03', '2026-01-04');
            INSERT INTO projects (id, name, created_at, updated_at)
            VALUES ('p1', 'inbox', '2026-01-01', '2026-01-02');
            """
        )
        await conn.commit()


@pytest.mark.asyncio
async def test_migrate_aligns_legacy_items_in_place(tmp_path: Path) -> None:
    db_path = str(tmp_path / "legacy.db")
    await _seed_legacy_unified_tables(db_path)

    cache = make_cache(db_path)
    await cache.open()
    try:
        await cache.migrate()  # must not raise
        versions = await cache.list_schema_versions()
        assert max(versions) >= 7  # every shipped migration applied
        items_cols = await cache._column_names("items")
        assert "source" in items_cols
        assert "external_id" in items_cols
        assert "external_url" in items_cols
        assert "assigned_to_me" in items_cols
        assert "raw_payload" in items_cols
        projects_cols = await cache._column_names("projects")
        assert "source" in projects_cols
        assert "external_id" in projects_cols
        # Legacy rows survive and get the local-source default.
        conn = cache._require_conn()
        async with conn.execute("SELECT id, source, external_id FROM items ORDER BY id") as cur:
            rows = [dict(row) async for row in cur]
        assert [r["id"] for r in rows] == ["i1", "i2"]
        assert {r["source"] for r in rows} == {"local"}
        # external_id backfilled to id so the unique key has no NULLs.
        assert {r["external_id"] for r in rows} == {"i1", "i2"}
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_align_is_idempotent_on_fresh_db(tmp_path: Path) -> None:
    """Fresh DB must still migrate cleanly; alignment is a no-op there."""
    cache = make_cache(str(tmp_path / "fresh.db"))
    await cache.open()
    try:
        await cache.migrate()
        await cache.migrate()  # second call must not raise either
        items_cols = await cache._column_names("items")
        assert "source" in items_cols
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_align_is_idempotent_on_already_unified_db(tmp_path: Path) -> None:
    """A DB that already has unified columns must not re-add or error."""
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    try:
        await cache.migrate()
        applied = await cache.list_schema_versions()
    finally:
        await cache.close()

    cache2 = make_cache(str(tmp_path / "u.db"))
    await cache2.open()
    try:
        await cache2.migrate()
        assert await cache2.list_schema_versions() == applied
    finally:
        await cache2.close()


@pytest.mark.asyncio
async def test_legacy_items_page_views_do_not_raise(tmp_path: Path) -> None:
    """Regression: dashboard build_view used to crash with TypeError on naive
    timestamps from legacy DBs (`created_at='2026-01-01'`). The fixed read
    path treats naive datetimes as UTC so subtractions don't blow up."""
    from notesmcp.aggregator.build import build_sources
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore
    from notesmcp.services import tasks as tasks_service
    from notesmcp.services import today as today_service

    db_path = str(tmp_path / "legacy.db")
    await _seed_legacy_unified_tables(db_path)
    cache = make_cache(db_path)
    await cache.open()
    try:
        await cache.migrate()
        settings = Settings()
        store = CredentialStore(cache=cache, master_key="k" * 43)
        sources = await build_sources(
            names=["local"], cache=cache, settings=settings, credential_store=store
        )
        svc = AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )
        today = await today_service.today_view(svc)  # must not raise TypeError on naive timestamps
        tasks = await tasks_service.tasks_view(svc, include_done=True)
        assert len(tasks["items"]) + tasks["done_total"] >= 0
        assert today["week"]["open"] >= 0
        assert len(today["recent"]) >= 1
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_legacy_items_remain_findable_after_alignment(tmp_path: Path) -> None:
    """After alignment, legacy items show up through the unified read path."""
    db_path = str(tmp_path / "legacy.db")
    await _seed_legacy_unified_tables(db_path)
    cache = make_cache(db_path)
    await cache.open()
    try:
        await cache.migrate()
        rows = await cache.find_item_rows(limit=10)
        ids = {r["id"] for r in rows}
        assert ids == {"i1", "i2"}
        # Filtering by source='local' returns the aligned rows.
        local_rows = await cache.find_item_rows(source="local", limit=10)
        assert {r["id"] for r in local_rows} == {"i1", "i2"}
    finally:
        await cache.close()


@pytest.mark.sqlite_only(reason="the standalone app was SQLite only")
async def test_a_file_that_began_as_the_standalone_app_gets_the_snooze_index(
    tmp_path: Path,
) -> None:
    """Its own idx_items_snoozed (on the raw column) once kept the julianday() index out."""
    path = tmp_path / "standalone.db"
    await make_standalone_app_database(path)
    cache = make_cache(str(path))
    await cache.open()
    try:
        await cache.migrate()
        conn = cache._require_conn()
        async with conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name IN "
            "('items', 'dependencies') AND sql IS NOT NULL"
        ) as cur:
            indexes = {str(name): str(sql) for name, sql in await cur.fetchall()}
    finally:
        await cache.close()
    assert "julianday(snoozed_until)" in indexes["idx_items_snoozed"]
    assert not {
        "idx_items_due",
        "idx_items_archived",
        "idx_deps_blocked",
        "idx_deps_blocker",
    } & set(indexes)
