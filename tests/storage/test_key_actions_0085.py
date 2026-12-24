"""Migration 0085: a key's stored actions follow the renamed project-update tools and the
record-type edit merged into update_record_type, so an action-limited key keeps working."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache
from tests.storage.test_key_action_rename_migration import _actions, _key


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "keys.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_the_renamed_actions_follow_into_a_keys_list(cache: UnifiedCache) -> None:
    await _key(
        cache, "nmk_old", ["list_updates", "post_update", "replace_record_type", "list_tags"]
    )
    await _key(cache, "nmk_both", ["replace_record_type", "update_record_type"])
    await cache._db.execute("DELETE FROM _schema_version WHERE version >= 85")
    await cache.migrate()
    assert await _actions(cache, "nmk_old") == {
        "list_project_updates",
        "post_project_update",
        "update_record_type",
        "list_tags",
    }
    both = await cache._db.fetch_one(
        "SELECT actions FROM api_key_limits WHERE key_prefix = ?", ("nmk_both",)
    )
    assert both is not None and json.loads(both[0]) == ["update_record_type"]
