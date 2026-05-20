"""BlobAdapter: StorageAdapter that persists the whole dataset as one JSON blob."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notesmcp.adapters.blob._serde import dump_document, load_document
from notesmcp.adapters.blob._store import _BlobStore
from notesmcp.adapters.blob.cache import _Cache
from notesmcp.core.ids import ItemId, ProjectId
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

    # --- StorageAdapter Protocol methods — implemented in W6.6 / W6.7 ---
    async def get_item(self, item_id: ItemId) -> Item:
        raise NotImplementedError("get_item lands in W6.6")

    async def create_item(self, item: Item) -> None:
        raise NotImplementedError("create_item lands in W6.6")

    async def update_item(self, item: Item) -> None:
        raise NotImplementedError("update_item lands in W6.6")

    async def archive_item(self, item_id: ItemId) -> None:
        raise NotImplementedError("archive_item lands in W6.6")

    async def find_items(self, query: ItemQuery) -> list[Item]:
        raise NotImplementedError("find_items lands in W6.6")

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        raise NotImplementedError("search lands in W6.6")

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
