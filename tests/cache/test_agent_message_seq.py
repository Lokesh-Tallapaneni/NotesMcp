"""Agent messages keep insertion order in ``seq``, so the cursor needs no SQLite ``rowid`` (WP9)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from notesmcp.cache.unified import _MIGRATIONS_DIR, UnifiedCache
from tests.databases import make_cache


class _At51(UnifiedCache):
    _MIGRATIONS_DIR = None  # type: ignore[assignment]


@pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
async def test_messages_stored_before_the_upgrade_keep_their_order(tmp_path: Path) -> None:
    older = tmp_path / "older"
    older.mkdir()
    for sql in _MIGRATIONS_DIR.glob("*.sql"):
        if int(sql.stem.split("_", 1)[0]) <= 51:
            shutil.copy(sql, older / sql.name)
    _At51._MIGRATIONS_DIR = older
    db = str(tmp_path / "notes.db")
    old = _At51(path=db)
    await old.open()
    await old.migrate()
    # Ids out of order: insertion order, not id order, is what a cursor follows.
    for message_id in ("m3", "m1", "m2"):
        await old._require_conn().execute(
            "INSERT INTO agent_messages (id, from_prefix, to_prefix, body, created_at) "
            "VALUES (?, 'a', 'b', ?, '2026-12-11T00:00:00+00:00')",
            (message_id, message_id),
        )
    await old._require_conn().commit()
    await old.close()

    cache = make_cache(db)
    await cache.open()
    try:
        await cache.migrate()
        stored = await cache.insert_agent_message(
            message_id="m0",
            from_prefix="a",
            to_prefix="b",
            reply_to=None,
            body="m0",
            created_at="2026-12-11T00:00:01+00:00",
            max_unacked=100,
            prune_acked_before="2000-01-01T00:00:00+00:00",
        )
        assert stored
        after = await cache.list_inbox_messages(
            recipient_prefix="b", from_prefix=None, after_message_id="m3", limit=10
        )
        assert [m["id"] for m in after] == ["m1", "m2", "m0"]
    finally:
        await cache.close()
