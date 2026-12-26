"""Migration 0091: the record event log starts with each record's History, existing webhooks and
automations read it from its end, and what they stored keeps its meaning."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from tests.cache.test_automations_store import NOW, _automation, _channel
from tests.cache.test_record_events import _record
from tests.databases import make_cache

_NEW = (
    "webhook_attempt_records",
    "automation_run_records",
    "automation_record_cursors",
    "webhook_rules",
    "record_events",
)
FLAT = {"kind": "task", "tags_all": ["a", "b"], "changed_fields": ["due_at"]}


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "old.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_an_upgraded_database_reads_on_from_where_it_was(cache: UnifiedCache) -> None:
    await _record(cache)
    await cache.add_webhook(webhook_id="w1", url="https://x", events=["item.updated"],
                            project_id=None, at=NOW)  # fmt: skip
    await cache.automations.save_channel(_channel(), bump=True)
    await cache.automations.save_automation(_automation())
    # As version 90 left it: the flat conditions, and none of the new tables.
    db = cache._db
    await db.execute("UPDATE automations SET conditions = ?, events = ? WHERE id = 'a1'",
                     (json.dumps(FLAT), '["item.updated"]'))  # fmt: skip
    for table in _NEW:
        await db.execute(f"DROP TABLE {table}")
    await db.execute("DELETE FROM _schema_version WHERE version >= 91")
    await cache.migrate()
    (event,) = await cache.records.list_record_events_after(0, limit=9)
    assert event["op"] == "create" and event["project_id"] == "p1"
    hook = await cache.get_webhook("w1")
    assert hook is not None and hook.conditions == {} and hook.record_cursor == event["id"]
    automation = await cache.automations.get_automation("a1")
    assert automation is not None and automation.record_cursor == event["id"]
    assert automation.conditions == {
        "match": "all",
        "groups": [
            {
                "match": "all",
                "rules": [
                    {"field": "item.tags", "op": "all_of", "value": ["a", "b"]},
                    {"field": "item.kind", "op": "is", "value": "task"},
                    {"field": "change.fields", "op": "any_of", "value": ["due_at"]},
                ],
            }
        ],
    }
    # Run again it changes nothing: the History is not logged twice.
    await db.execute("DELETE FROM _schema_version WHERE version >= 91")
    await cache.migrate()
    assert len(await cache.records.list_record_events_after(0, limit=9)) == 1
