"""BlobAdapter: StorageAdapter that persists the whole dataset as one JSON blob."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notesmcp.adapters.blob._row import (
    item_to_row,
    project_to_row,
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.adapters.blob._serde import dump_document, load_document
from notesmcp.adapters.blob._store import _BlobStore
from notesmcp.adapters.blob.cache import _Cache
from notesmcp.adapters.row_utils import parse_tag_csv
from notesmcp.core import limits
from notesmcp.core.errors import AdapterError, ConfigError, CycleError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo

# Blob sources load and rewrite the whole document, so cap it; see _check_size.
MAX_BLOB_BYTES = limits.MAX_BLOB_BYTES

logger = logging.getLogger(__name__)


class BlobAdapter:
    """StorageAdapter backed by a single JSON blob in a remote store.

    The whole dataset lives in one blob; a local SQLite cache is the working
    copy. Writes mutate the cache then re-upload the blob (write-through).
    sync() downloads the blob and replaces the cache.
    """

    def __init__(self, *, store: _BlobStore, cache_path: Path) -> None:
        self._store = store
        self._cache = _Cache(path=cache_path)
        # >0 while inside a transaction(); suppresses per-mutation _flush().
        self._tx_depth = 0

    @classmethod
    def for_store(cls, name: str, *, cache_path: Path, **store_kwargs: Any) -> BlobAdapter:
        """Build a BlobAdapter from a registered store factory by name."""
        # Importing notesmcp.adapters.blob ensures every store module's
        # @register_store decorator has applied (handled by package __init__).
        import notesmcp.adapters.blob  # noqa: F401
        from notesmcp.adapters.blob._registry import _STORE_REGISTRY

        factory = _STORE_REGISTRY.get(name)
        if factory is None:
            known = ", ".join(sorted(_STORE_REGISTRY)) or "<empty>"
            raise ConfigError(f"unknown blob store {name!r}; known: {known}")
        return cls(store=factory(**store_kwargs), cache_path=cache_path)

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

    def _check_size(self, size: int, action: str) -> None:
        if size > MAX_BLOB_BYTES:
            raise AdapterError(
                backend=self._store.name,
                message=(
                    f"cannot {action}: the document is {size / 1_048_576:.1f} MiB, over the "
                    f"{MAX_BLOB_BYTES // 1_048_576} MiB limit. Blob sources hold the whole vault "
                    "in "
                    "memory and rewrite it on every change, so they are for small-vault use only; "
                    "move larger data to GitHub, Notion, Azure DevOps or Todoist."
                ),
            )

    async def _load(self) -> None:
        data = await self._store.download()
        if data:
            self._check_size(len(data), "load the remote document")
            await load_document(self._cache, data)

    async def _flush(self) -> None:
        if self._tx_depth > 0:
            return
        data = await dump_document(self._cache)
        self._check_size(len(data), "upload the document")
        await self._store.upload(data)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        """Batch mutations into one remote upload at commit.

        Each mutation normally re-uploads the whole blob. Wrapping N mutations
        in ``async with adapter.transaction():`` collapses that to a single
        upload at successful exit. If the block raises, no upload happens — the
        cache may be ahead of the remote until the next successful mutation or
        ``sync()``.
        """
        self._tx_depth += 1
        try:
            yield
        except BaseException:
            self._tx_depth -= 1
            raise
        else:
            self._tx_depth -= 1
            if self._tx_depth == 0:
                await self._flush()

    async def backend_info(self) -> BackendInfo:
        return {
            "backend": self._store.name,
            "identity": dict(self._store.identity),
            "is_remote": True,
        }

    async def sync(self) -> None:
        await self._load()
        await self._cache.set_sync_state("last_sync_at", datetime.now(UTC).isoformat())
        logger.info("blob sync completed", extra={"store": self._store.describe()})

    async def sync_status(self) -> dict[str, Any]:
        last_sync = await self._cache.get_sync_state("last_sync_at")
        item_rows = await self._cache.find_item_rows(
            include_archived=True, include_snoozed=True, limit=10_000
        )
        project_rows = await self._cache.list_project_rows(include_archived=True)
        tag_rows = await self._cache.list_tag_rows()
        return {
            "backend": self._store.name,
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
        return row_to_item(row, frozenset(TagId(t) for t in tag_ids), source=self._store.name)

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
        return [
            row_to_item(r, parse_tag_csv(r["tag_ids_csv"]), source=self._store.name) for r in rows
        ]

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        rows = await self._cache.search_item_rows(text, limit)
        return [
            row_to_item(r, parse_tag_csv(r["tag_ids_csv"]), source=self._store.name) for r in rows
        ]

    async def get_project(self, project_id: ProjectId) -> Project:
        row = await self._cache.get_project_row(project_id)
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return row_to_project(row)

    async def create_project(self, project: Project) -> None:
        await self._cache.create_project(project_to_row(project))
        await self._flush()

    async def update_project(self, project: Project) -> None:
        await self._cache.update_project(project_to_row(project))
        await self._flush()

    async def archive_project(self, project_id: ProjectId) -> None:
        await self._cache.archive_project(project_id)
        await self._flush()

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        rows = await self._cache.list_project_rows(include_archived=include_archived)
        return [row_to_project(r) for r in rows]

    async def get_or_create_tag(self, name: str) -> Tag:
        row = await self._cache.get_or_create_tag_row(name)
        await self._flush()
        return row_to_tag(row)

    async def list_tags(self) -> list[Tag]:
        rows = await self._cache.list_tag_rows()
        return [row_to_tag(r) for r in rows]

    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        if blocker == blocked:
            raise CycleError("item cannot block itself")
        if await self._cache.get_item_row(blocker) is None:
            raise NotFoundError(f"item {blocker} not found")
        if await self._cache.get_item_row(blocked) is None:
            raise NotFoundError(f"item {blocked} not found")
        if await self._cache.has_dep_cycle(str(blocker), str(blocked)):
            raise CycleError(f"dependency {blocker} -> {blocked} would create a cycle")
        await self._cache.add_dependency(str(blocker), str(blocked))
        await self._flush()

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        await self._cache.remove_dependency(str(blocker), str(blocked))
        await self._flush()

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blockers(str(item_id))
        return [ItemId(i) for i in ids]

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blocked_by(str(item_id))
        return [ItemId(i) for i in ids]
