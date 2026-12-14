from __future__ import annotations

import aiosqlite
import pytest

from tests.databases import make_cache

pytestmark = pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)

# ---------------------------------------------------------------------------
# Seed helpers — schemas match the real adapter migrations/0001_initial.sql
# ---------------------------------------------------------------------------


async def _seed_gh_table(path: str) -> None:
    """gh_items: state TEXT ('open'/'closed'), no done column, no gh_url."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE gh_items (
              id            TEXT PRIMARY KEY,
              gh_number     INTEGER NOT NULL UNIQUE,
              title         TEXT NOT NULL,
              body          TEXT NOT NULL DEFAULT '',
              state         TEXT NOT NULL,
              closed_at     TEXT,
              due_at        TEXT,
              snoozed_until TEXT,
              project_id    TEXT,
              created_at    TEXT NOT NULL,
              updated_at    TEXT NOT NULL,
              archived      INTEGER NOT NULL DEFAULT 0,
              etag          TEXT
            );
            INSERT INTO gh_items
              (id, gh_number, title, body, state, created_at, updated_at)
            VALUES
              ('gh1', 42, 'Fix login bug', '', 'open',  '2026-01-01', '2026-01-02'),
              ('gh2', 43, 'Add dark mode',  '', 'closed', '2026-01-03', '2026-01-04');
            """
        )
        await conn.commit()


async def _seed_td_table(path: str) -> None:
    """td_items: state TEXT ('open'/'closed'), td_id TEXT, no done column."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE td_items (
              id            TEXT PRIMARY KEY,
              td_id         TEXT NOT NULL UNIQUE,
              title         TEXT NOT NULL,
              body          TEXT NOT NULL DEFAULT '',
              state         TEXT NOT NULL,
              closed_at     TEXT,
              due_at        TEXT,
              snoozed_until TEXT,
              project_id    TEXT,
              priority      INTEGER NOT NULL DEFAULT 1,
              created_at    TEXT NOT NULL,
              updated_at    TEXT NOT NULL,
              archived      INTEGER NOT NULL DEFAULT 0
            );
            INSERT INTO td_items
              (id, td_id, title, state, created_at, updated_at)
            VALUES
              ('td1', 'TD-001', 'Buy groceries',   'open',   '2026-02-01', '2026-02-02'),
              ('td2', 'TD-002', 'Write unit tests', 'closed', '2026-02-03', '2026-02-04');
            """
        )
        await conn.commit()


async def _seed_az_table(path: str) -> None:
    """az_items: az_id INTEGER, state TEXT, done INTEGER explicit column."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE az_items (
              id            TEXT PRIMARY KEY,
              az_id         INTEGER NOT NULL UNIQUE,
              title         TEXT NOT NULL,
              body          TEXT NOT NULL DEFAULT '',
              state         TEXT NOT NULL,
              done          INTEGER NOT NULL DEFAULT 0,
              closed_at     TEXT,
              due_at        TEXT,
              snoozed_until TEXT,
              project_id    TEXT,
              created_at    TEXT NOT NULL,
              updated_at    TEXT NOT NULL,
              archived      INTEGER NOT NULL DEFAULT 0
            );
            INSERT INTO az_items
              (id, az_id, title, state, done, created_at, updated_at)
            VALUES
              ('az1', 1001, 'Sprint planning',   'Active', 0, '2026-03-01', '2026-03-02'),
              ('az2', 1002, 'Deploy to staging', 'Closed', 1, '2026-03-03', '2026-03-04');
            """
        )
        await conn.commit()


async def _seed_nt_table(path: str) -> None:
    """nt_items: nt_id TEXT, done INTEGER, no state column."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE nt_items (
              id            TEXT PRIMARY KEY,
              nt_id         TEXT NOT NULL UNIQUE,
              title         TEXT NOT NULL,
              body          TEXT NOT NULL DEFAULT '',
              done          INTEGER NOT NULL DEFAULT 0,
              done_at       TEXT,
              due_at        TEXT,
              snoozed_until TEXT,
              project_id    TEXT,
              created_at    TEXT NOT NULL,
              updated_at    TEXT NOT NULL,
              archived      INTEGER NOT NULL DEFAULT 0
            );
            INSERT INTO nt_items
              (id, nt_id, title, done, created_at, updated_at)
            VALUES
              ('nt1', 'NT-AAA', 'Q1 roadmap review', 0, '2026-04-01', '2026-04-02'),
              ('nt2', 'NT-BBB', 'Competitor analysis', 1, '2026-04-03', '2026-04-04');
            """
        )
        await conn.commit()


async def _seed_blob_table(path: str) -> None:
    """blob_items: is_task INTEGER, done INTEGER, no external native-id column."""
    async with aiosqlite.connect(path) as conn:
        await conn.executescript(
            """
            CREATE TABLE blob_items (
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
            INSERT INTO blob_items
              (id, title, is_task, done, created_at, updated_at)
            VALUES
              ('bl1', 'Meeting notes', 0, 0, '2026-05-01', '2026-05-02'),
              ('bl2', 'Send invoice',  1, 1, '2026-05-03', '2026-05-04');
            """
        )
        await conn.commit()


# ---------------------------------------------------------------------------
# Per-backend migration tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_migration_copies_gh_rows_into_unified_items(tmp_path) -> None:
    """Bug 1 fix: 0006_github_recache.sql clears cached github rows so the next
    sync repopulates with composite ``owner/repo#number`` external_ids. The
    0002 split copies legacy rows into ``items``; 0006 then wipes them. This
    test asserts the post-0006 end-state: the github source table is empty
    and the legacy table is preserved as ``_legacy_gh_items_v1``."""
    db = str(tmp_path / "u.db")
    await _seed_gh_table(db)
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()
    try:
        rows = await cache.find_item_rows(source="github")
    finally:
        await cache.close()
    assert rows == []
    # Legacy table renamed but preserved for inspection.
    async with (
        aiosqlite.connect(db) as conn,
        conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur,
    ):
        names = {row[0] async for row in cur}
    assert "_legacy_gh_items_v1" in names
    assert "gh_items" not in names


@pytest.mark.asyncio
async def test_migration_copies_td_rows_into_unified_items(tmp_path) -> None:
    db = str(tmp_path / "u.db")
    await _seed_td_table(db)
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()
    try:
        rows = await cache.find_item_rows(source="todoist")
    finally:
        await cache.close()
    assert {r["external_id"] for r in rows} == {"TD-001", "TD-002"}
    done_by_eid = {r["external_id"]: r["done"] for r in rows}
    assert done_by_eid["TD-001"] == 0
    assert done_by_eid["TD-002"] == 1
    async with (
        aiosqlite.connect(db) as conn,
        conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur,
    ):
        names = {row[0] async for row in cur}
    assert "_legacy_td_items_v1" in names
    assert "td_items" not in names


@pytest.mark.asyncio
async def test_migration_copies_az_rows_into_unified_items(tmp_path) -> None:
    db = str(tmp_path / "u.db")
    await _seed_az_table(db)
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()
    try:
        rows = await cache.find_item_rows(source="azure")
    finally:
        await cache.close()
    assert {r["external_id"] for r in rows} == {"1001", "1002"}
    done_by_eid = {r["external_id"]: r["done"] for r in rows}
    assert done_by_eid["1001"] == 0
    assert done_by_eid["1002"] == 1
    async with (
        aiosqlite.connect(db) as conn,
        conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur,
    ):
        names = {row[0] async for row in cur}
    assert "_legacy_az_items_v1" in names
    assert "az_items" not in names


@pytest.mark.asyncio
async def test_migration_copies_nt_rows_into_unified_items(tmp_path) -> None:
    db = str(tmp_path / "u.db")
    await _seed_nt_table(db)
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()
    try:
        rows = await cache.find_item_rows(source="notion")
    finally:
        await cache.close()
    assert {r["external_id"] for r in rows} == {"NT-AAA", "NT-BBB"}
    done_by_eid = {r["external_id"]: r["done"] for r in rows}
    assert done_by_eid["NT-AAA"] == 0
    assert done_by_eid["NT-BBB"] == 1
    async with (
        aiosqlite.connect(db) as conn,
        conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur,
    ):
        names = {row[0] async for row in cur}
    assert "_legacy_nt_items_v1" in names
    assert "nt_items" not in names


@pytest.mark.asyncio
async def test_migration_copies_blob_rows_into_unified_items(tmp_path) -> None:
    db = str(tmp_path / "u.db")
    await _seed_blob_table(db)
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()
    try:
        rows = await cache.find_item_rows(source="local")
    finally:
        await cache.close()
    assert {r["external_id"] for r in rows} == {"bl1", "bl2"}
    done_by_eid = {r["external_id"]: r["done"] for r in rows}
    assert done_by_eid["bl1"] == 0
    assert done_by_eid["bl2"] == 1
    async with (
        aiosqlite.connect(db) as conn,
        conn.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur,
    ):
        names = {row[0] async for row in cur}
    assert "_legacy_blob_items_v1" in names
    assert "blob_items" not in names


# ---------------------------------------------------------------------------
# Idempotency + fresh-install
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_migration_idempotent(tmp_path) -> None:
    """Re-running migrate is a no-op even after 0006_github_recache wipes
    the github source rows on first apply."""
    db = str(tmp_path / "u.db")
    await _seed_gh_table(db)
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()
    await cache.migrate()  # second run is a no-op
    try:
        rows = await cache.find_item_rows(source="github")
    finally:
        await cache.close()
    # 0006 deletes github rows so the next sync repopulates with composite keys.
    assert rows == []


@pytest.mark.asyncio
async def test_migration_tolerates_fresh_install(tmp_path) -> None:
    db = str(tmp_path / "u.db")  # no legacy tables seeded
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()
    try:
        rows = await cache.find_item_rows(source=None)
    finally:
        await cache.close()
    assert rows == []


# ---------------------------------------------------------------------------
# Schema-variation tolerance regression test (Step 5)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_migration_tolerates_unexpected_legacy_schema(tmp_path) -> None:
    """A legacy table with extra/missing columns shouldn't crash the whole
    migration — just skip its block and log a warning."""
    db = str(tmp_path / "u.db")
    async with aiosqlite.connect(db) as conn:
        # gh_items with an unexpected schema — missing gh_number (required by migration)
        await conn.execute("CREATE TABLE gh_items (id TEXT PRIMARY KEY, surprise TEXT)")
        await conn.execute("INSERT INTO gh_items VALUES ('X', 'unexpected')")
        await conn.commit()
    cache = make_cache(db)
    await cache.open()
    await cache.migrate()  # must not raise
    try:
        rows = await cache.find_item_rows(source="github")
    finally:
        await cache.close()
    # No rows migrated because the schema didn't match, but the migration
    # itself succeeded (and other backend blocks could have run).
    assert rows == []
