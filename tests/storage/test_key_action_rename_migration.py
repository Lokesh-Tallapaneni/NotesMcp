"""Migrations 0074 and 0075 keep a stored key's action list naming only real actions.

Comments on records moved into ``create_comment``, comment edits are ``update_comment``, and a
project is restored with ``update_project`` (the ``archive_project`` action), so a key that held
the old names holds the new ones after an upgrade.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

T0 = "2026-12-19T10:00:00+00:00"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "keys.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _key(cache: UnifiedCache, prefix: str, actions: list[str]) -> None:
    await cache.insert_api_key(
        prefix=prefix,
        secret_sha256=b"x" * 32,
        label=prefix,
        created_at=T0,
        scope="write",
        expires_at=None,
        kind="agent",
        actions_json=json.dumps(actions),
    )


async def _actions(cache: UnifiedCache, prefix: str) -> set[str]:
    row = await cache._db.fetch_one(
        "SELECT actions FROM api_key_limits WHERE key_prefix = ?", (prefix,)
    )
    assert row is not None
    return set(json.loads(row[0]))


async def test_an_upgrade_renames_the_old_tool_names_in_a_keys_actions(
    cache: UnifiedCache,
) -> None:
    old = ["comment_record", "edit_comment", "edit_record_comment", "list_tags", "restore_project"]
    await _key(cache, "nmk_old", old)
    await _key(cache, "nmk_new", ["create_comment", "update_comment"])
    await cache._db.execute("DELETE FROM _schema_version WHERE version >= 74")
    await cache.migrate()
    assert await _actions(cache, "nmk_old") == {
        "archive_project",
        "create_comment",
        "list_tags",
        "update_comment",
        "update_record_comment",
    }
    assert await _actions(cache, "nmk_new") == {"create_comment", "update_comment"}


async def test_an_upgrade_drops_the_retired_actions_and_adds_none(cache: UnifiedCache) -> None:
    # Migration 0075: side reads folded into find_items and page helpers moved to /api/ui.
    await _key(cache, "nmk_mix", ["api_graph_view", "list_tags", "parse_date", "search_items"])
    await _key(cache, "nmk_last", ["list_tags", "search_record_text"])
    await _key(cache, "nmk_only", ["api_task_statuses"])
    await _key(cache, "nmk_keep", ["api_item_view", "list_tags"])
    await cache._db.execute("DELETE FROM _schema_version WHERE version >= 75")
    await cache.migrate()
    assert await _actions(cache, "nmk_mix") == {"list_tags", "search_items"}
    assert await _actions(cache, "nmk_last") == {"list_tags"}
    assert await _actions(cache, "nmk_only") == set()
    assert await _actions(cache, "nmk_keep") == {"api_item_view", "list_tags"}
