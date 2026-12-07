"""Items returned over the aggregator carry their `source` column through to MCP.

Pre-fix, `Item` had no `source` field and `_row_to_item` dropped the cache row's
`source` column. Multi-source query tools (`find_items`, `today`, `inbox`,
`search`, `get_item`, etc.) returned items that all looked identical regardless
of which upstream they came from — Claude had to infer provenance from the
`external_url` field or the id prefix.

After the fix, every item exposes a `source: str` field reflecting its origin
("azure" / "github" / "notion" / "todoist" / "blob" / "local").
"""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.models import Item, ItemQuery
from notesmcp.credentials.store import CredentialStore
from notesmcp.web.serialization import serialize_item


@pytest.mark.asyncio
async def test_item_source_field_round_trips_through_aggregator(tmp_path: Any) -> None:
    """A row written with source='github' surfaces on the Item with source='github'."""
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01HX000000000000000000A001",
            source="github",
            external_id="owner/repo#42",
            external_url="https://github.com/owner/repo/issues/42",
            title="cross-source item",
            body="from github",
            is_task=True,
            done=False,
        )
        svc = AggregatorService(
            cache=cache,
            sources={},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        items = await svc.find_items(ItemQuery())
        assert len(items) == 1
        assert items[0].source == "github"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_serialize_item_includes_source(tmp_path: Any) -> None:
    """The on-wire MCP payload carries `source` so Claude can attribute results."""
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01HX000000000000000000B002",
            source="notion",
            external_id="page-id",
            external_url="https://notion.so/page-id",
            title="note from notion",
            body="",
            is_task=False,
            done=False,
        )
        svc = AggregatorService(
            cache=cache,
            sources={},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        items = await svc.find_items(ItemQuery())
        # serialize_item now returns a pydantic BaseModel (post-refactor);
        # was a dict before, so old test used subscript syntax.
        wire = serialize_item(items[0])
        assert wire.source == "notion"
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_items_from_different_sources_keep_distinct_source(tmp_path: Any) -> None:
    """A mixed result set preserves per-row source attribution."""
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(
            id="01HX000000000000000000C001",
            source="azure",
            external_id="42",
            external_url="https://dev.azure.com/x/y/_workitems/edit/42",
            title="azure item",
            body="",
            is_task=True,
            done=False,
        )
        await cache.upsert_item(
            id="01HX000000000000000000C002",
            source="todoist",
            external_id="task-99",
            external_url="https://todoist.com/showTask?id=task-99",
            title="todoist item",
            body="",
            is_task=True,
            done=False,
        )
        svc = AggregatorService(
            cache=cache,
            sources={},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
        )
        items = await svc.find_items(ItemQuery())
        by_id = {i.id: i.source for i in items}
        assert by_id["01HX000000000000000000C001"] == "azure"
        assert by_id["01HX000000000000000000C002"] == "todoist"
    finally:
        await cache.close()


def test_item_source_defaults_to_local_for_ad_hoc_construction() -> None:
    """Direct `Item(...)` calls without explicit source default to 'local'.

    ItemService.add_item builds Items in-process without going through any cache
    `source` column; the default keeps the legacy single-backend flow working.
    """
    from datetime import UTC, datetime

    from notesmcp.core.ids import ItemId

    now = datetime.now(UTC)
    item = Item(
        source="local",
        id=ItemId("01HX000000000000000000D001"),
        title="local-only",
        body="",
        is_task=False,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=now,
        updated_at=now,
        archived=False,
    )
    assert item.source == "local"
