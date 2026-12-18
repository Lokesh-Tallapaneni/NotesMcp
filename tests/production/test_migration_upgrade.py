"""Upgrading an existing database through the migrations added for production use (0010-0014).

A database at schema 9 (before relationships, keys scopes, checkpoints and the new search index)
holds real data; migrating it must keep that data, backfill the search index, keep old API keys
working with full access, and leave a pre-migration backup behind.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from notesmcp.cache.unified import _MIGRATIONS_DIR, UnifiedCache
from notesmcp.security import api_keys as ak
from tests.databases import SQLITE_UPGRADE, make_cache


class _SchemaNine(UnifiedCache):
    """The cache as it was before migration 0010."""

    _MIGRATIONS_DIR = None  # set per test


async def _make_old_database(path: Path, migrations: Path) -> None:
    for sql in sorted(_MIGRATIONS_DIR.glob("*.sql")):
        if int(sql.stem.split("_", 1)[0]) <= 9:
            shutil.copy(sql, migrations / sql.name)
    _SchemaNine._MIGRATIONS_DIR = migrations  # type: ignore[assignment]
    old = _SchemaNine(path=str(path))
    await old.open()
    await old.migrate()
    conn = old._require_conn()
    await conn.execute(
        "INSERT INTO items (id, source, external_id, title, body, created_at, updated_at) "
        "VALUES ('i1', 'github', 'acme/web#501', 'Retry the export', 'body text', "
        "'2026-01-01', '2026-01-02')"
    )
    await conn.execute("INSERT INTO tags (id, name) VALUES ('t1', 'urgent')")
    await conn.execute("INSERT INTO item_tags (item_id, tag_id) VALUES ('i1', 't1')")
    await conn.execute(
        "INSERT INTO api_keys (prefix, secret_sha256, label, created_at) "
        "VALUES ('oldkey01', x'00', 'pre-scopes key', '2026-01-01')"
    )
    assert await old.list_schema_versions() == list(range(1, 10))
    await old.close()


@SQLITE_UPGRADE
async def test_upgrade_from_schema_9_keeps_data_and_adds_the_new_features(tmp_path: Path) -> None:
    migrations = tmp_path / "old_migrations"
    migrations.mkdir()
    db = tmp_path / "notes.db"
    await _make_old_database(db, migrations)

    upgraded = make_cache(str(db))
    await upgraded.open()
    try:
        await upgraded.migrate()
        assert (await upgraded.list_schema_versions())[-1] >= 14

        # data survived
        row = await upgraded.get_item_row("i1")
        assert row is not None and row["title"] == "Retry the export"
        assert row["parent_item_id"] is None and row["is_placeholder"] == 0

        # the new search index was backfilled from existing rows: ids and tags are searchable
        assert [r["id"] for r in await upgraded.search_item_rows("501")] == ["i1"]
        assert [r["id"] for r in await upgraded.search_item_rows("urgent")] == ["i1"]
        status = await upgraded.get_fts_status()
        assert status.in_sync

        # old API keys keep full access and have no expiry
        (key,) = await ak.list_keys(upgraded)
        assert (key.label, key.scope, key.expires_at) == ("pre-scopes key", "admin", None)

        # new tables work
        await upgraded.set_sync_checkpoint("github:acme/web", "2026-01-02T00:00:00Z")
        assert await upgraded.get_sync_checkpoint("github:acme/web") == "2026-01-02T00:00:00Z"
        await upgraded.record_item_change(
            item_id="i1",
            op="update_item",
            actor_prefix="p",
            actor_label="l",
            request_id="r",
            by_agent=True,
        )
        assert (await upgraded.list_changes(item_id="i1"))[0]["actor_label"] == "l"
    finally:
        await upgraded.close()

    backups = list(tmp_path.glob("notes.db.pre-migrate-*.bak"))
    assert len(backups) == 1, "an upgrade must leave a pre-migration backup"
    restored = _SchemaNine(path=str(backups[0]))
    await restored.open()
    try:
        assert await restored.list_schema_versions() == list(range(1, 10))
        # Raw SQL: the current read paths expect tables a schema-9 backup does not have.
        async with restored._require_conn().execute("SELECT id FROM items") as cur:
            assert [r["id"] async for r in cur] == ["i1"]
    finally:
        await restored.close()
