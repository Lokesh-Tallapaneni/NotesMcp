"""The cache's domains: new ones are repositories on the shared database, not mixins.

``UnifiedCache`` keeps the mixins it has (each moves to a repository when its domain is next
reworked, as agents and records did); a new domain reaches it as ``cache.<domain>``.
"""

from __future__ import annotations

import json
import pathlib
from collections.abc import AsyncIterator

import pytest

from notesmcp.cache.records import RecordStore
from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

# The mixins UnifiedCache still has. Only ever shrinks: a domain leaves this list when it moves.
MIXINS = {
    "AggregatesMixin", "ApiKeysMixin", "AppSettingsMixin", "AssigneesMixin", "AttachmentsMixin",
    "CatalogMixin", "ChangesMixin", "CommentsMixin", "CredentialsMixin", "IdempotencyMixin",
    "ItemRowsMixin", "PinsMixin", "PlansMixin", "PrioritiesMixin", "ProjectPeopleMixin",
    "ProjectUpdatesMixin", "PurgeMixin", "RecurrenceMixin", "RelationshipsMixin",
    "RemoteKeysMixin", "SavedViewsMixin", "SearchMixin", "SnapshotMixin", "SyncStateMixin",
    "WebhooksMixin",
}  # fmt: skip


def test_no_domain_joins_the_cache_as_a_mixin() -> None:
    mixins = {b.__name__ for b in UnifiedCache.__bases__} - {"CacheBase"}
    assert mixins - MIXINS == set(), "add a repository (cache._host.CacheRepository) instead"
    assert MIXINS - mixins == set(), "a domain moved out: take it off MIXINS"


def test_record_queries_live_only_on_cache_records() -> None:
    record_queries = {n for n in dir(RecordStore) if not n.startswith("_")} - {
        "transaction",
        "defer_until_commit",
    }
    assert record_queries and not record_queries & set(dir(UnifiedCache))


@pytest.fixture
async def cache(tmp_path: pathlib.Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _new_type(cache: UnifiedCache, name: str) -> None:
    await cache.records.create_record_type(
        project_id="p", name=name, purpose="p", schema_json=json.dumps({"name": name}),
        summary_fields=["name"], key_fields=["name"], mode="enforce", author="tester",
    )  # fmt: skip


async def test_a_read_snapshot_reads_records_at_its_moment(cache: UnifiedCache) -> None:
    await _new_type(cache, "Before")
    async with cache.read_snapshot() as view:
        frozen = view is not cache  # a backend without snapshots hands back the live cache
        await _new_type(cache, "After")
        seen = [t["name"] for t in await view.records.list_all_record_types()]
    assert seen == (["Before"] if frozen else ["Before", "After"])
    assert [t["name"] for t in await cache.records.list_all_record_types()] == ["Before", "After"]
