"""BlobAdapter: StorageAdapter that persists the whole dataset as one JSON blob."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notesmcp.adapters.blob._row import item_to_row, parse_tag_csv, row_to_item
from notesmcp.adapters.blob._serde import dump_document, load_document
from notesmcp.adapters.blob._store import _BlobStore
from notesmcp.adapters.blob.cache import _Cache
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag

logger = logging.getLogger(__name__)

_BACKEND = "blob"


class BlobAdapter:
    """StorageAdapter backed by a single JSON blob in a remote store.

    The whole dataset lives in one blob; a local SQLite cache is the working
    copy. Writes mutate the cache then re-upload the blob (write-through).
    sync() downloads the blob and replaces the cache.
    """

    def __init__(self, *, store: _BlobStore, cache_path: Path) -> None:
        self._store = store
        self._cache = _Cache(path=cache_path)

    async def open(self) -> None:
        await self._cache.open()
        await self._cache.migrate()
        await self._store.open()
        await self._load()
        logger.info("blob adapter opened", extra={"store": self._store.describe()})

    async def close(self) -> None:
        await self._store.close()
        await self._cache.close()

    async def migrate(self) -> None:
        await self._cache.migrate()

    async def schema_versions(self) -> list[int]:
        return await self._cache.schema_versions()

    async def _load(self) -> None:
        data = await self._store.download()
        if data:
            await load_document(self._cache, data)

    async def _flush(self) -> None:
        await self._store.upload(await dump_document(self._cache))

    async def sync(self) -> None:
        await self._load()
        await self._cache.set_sync_state(
            "last_sync_at", datetime.now(UTC).isoformat()
        )
        logger.info("blob sync completed", extra={"store": self._store.describe()})

    async def sync_status(self) -> dict[str, Any]:
        last_sync = await self._cache.get_sync_state("last_sync_at")
        item_rows = await self._cache.find_item_rows(
            include_archived=True, include_snoozed=True, limit=10_000
        )
        project_rows = await self._cache.list_project_rows(include_archived=True)
        tag_rows = await self._cache.list_tag_rows()
        return {
            "backend": _BACKEND,
            "store": self._store.describe(),
            "last_sync_at": last_sync,
            "items_cached": len(item_rows),
            "projects_cached": len(project_rows),
            "tags_cached": len(tag_rows),
        }

    # --- StorageAdapter Protocol methods — items (W6.6) ---

    async def get_item(self, item_id: ItemId) -> Item:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = await self._cache.get_item_tag_ids(item_id)
        return row_to_item(row, frozenset(TagId(t) for t in tag_ids))

    async def create_item(self, item: Item) -> None:
        await self._cache.create_item(item_to_row(item))
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})
        await self._flush()

    async def update_item(self, item: Item) -> None:
        await self._cache.update_item(item_to_row(item))
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})
        await self._flush()

    async def archive_item(self, item_id: ItemId) -> None:
        await self._cache.archive_item(item_id)
        await self._flush()

    async def find_items(self, query: ItemQuery) -> list[Item]:
        rows = await self._cache.find_item_rows(
            project_id=str(query.project_id) if query.project_id else None,
            tag_ids=frozenset(str(t) for t in query.tag_ids),
            is_task=query.is_task,
            done=query.done,
            due_before=query.due_before.isoformat() if query.due_before else None,
            due_after=query.due_after.isoformat() if query.due_after else None,
            include_snoozed=query.include_snoozed,
            include_archived=query.include_archived,
            ready_only=query.ready_only,
            limit=query.limit,
            offset=query.offset,
            order_by=query.order_by,
            order=query.order,
        )
        return [row_to_item(r, parse_tag_csv(r["tag_ids_csv"])) for r in rows]

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        rows = await self._cache.search_item_rows(text, limit)
        return [row_to_item(r, parse_tag_csv(r["tag_ids_csv"])) for r in rows]

    async def get_project(self, project_id: ProjectId) -> Project:
        raise NotImplementedError("get_project lands in W6.7")

    async def create_project(self, project: Project) -> None:
        raise NotImplementedError("create_project lands in W6.7")

    async def update_project(self, project: Project) -> None:
        raise NotImplementedError("update_project lands in W6.7")

    async def archive_project(self, project_id: ProjectId) -> None:
        raise NotImplementedError("archive_project lands in W6.7")

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        raise NotImplementedError("list_projects lands in W6.7")

    async def get_or_create_tag(self, name: str) -> Tag:
        raise NotImplementedError("get_or_create_tag lands in W6.7")

    async def list_tags(self) -> list[Tag]:
        raise NotImplementedError("list_tags lands in W6.7")

    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("add_dependency lands in W6.7")

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("remove_dependency lands in W6.7")

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blockers lands in W6.7")

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blocked_by_item lands in W6.7")
