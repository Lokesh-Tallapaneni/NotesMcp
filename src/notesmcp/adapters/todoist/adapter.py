"""TodoistAdapter: StorageAdapter backed by Todoist Sync API v9 + a local SQLite cache."""

from __future__ import annotations

import logging
from pathlib import Path

from notesmcp.adapters.todoist.cache import _Cache
from notesmcp.adapters.todoist.client import _TodoistClient
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery, Project, Tag

logger = logging.getLogger(__name__)

_BACKEND = "todoist"


class TodoistAdapter:
    """Storage adapter writing through to Todoist Sync API with a local cache."""

    def __init__(
        self,
        *,
        token: str,
        cache_path: Path,
        request_timeout: float = 30.0,
    ) -> None:
        self._client = _TodoistClient(token=token, request_timeout=request_timeout)
        self._cache = _Cache(path=cache_path)

    async def open(self) -> None:
        await self._cache.open()
        await self._cache.migrate()
        await self._client.open()
        logger.info("todoist adapter opened")

    async def close(self) -> None:
        await self._client.close()
        await self._cache.close()

    async def migrate(self) -> None:
        await self._cache.migrate()

    async def schema_versions(self) -> list[int]:
        return await self._cache.schema_versions()

    # StorageAdapter Protocol methods — implemented in later wave tasks

    async def sync(self) -> None:
        raise NotImplementedError("sync lands in W3.14")

    async def get_item(self, item_id: ItemId) -> Item:
        raise NotImplementedError("get_item lands in W3.13")

    async def create_item(self, item: Item) -> None:
        raise NotImplementedError("create_item lands in W3.10")

    async def update_item(self, item: Item) -> None:
        raise NotImplementedError("update_item lands in W3.10")

    async def archive_item(self, item_id: ItemId) -> None:
        raise NotImplementedError("archive_item lands in W3.10")

    async def find_items(self, query: ItemQuery) -> list[Item]:
        raise NotImplementedError("find_items lands in W3.13")

    async def get_project(self, project_id: ProjectId) -> Project:
        raise NotImplementedError("get_project lands in W3.12")

    async def create_project(self, project: Project) -> None:
        raise NotImplementedError("create_project lands in W3.12")

    async def update_project(self, project: Project) -> None:
        raise NotImplementedError("update_project lands in W3.12")

    async def archive_project(self, project_id: ProjectId) -> None:
        raise NotImplementedError("archive_project lands in W3.12")

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        raise NotImplementedError("list_projects lands in W3.13")

    async def get_or_create_tag(self, name: str) -> Tag:
        raise NotImplementedError("get_or_create_tag lands in W3.12")

    async def list_tags(self) -> list[Tag]:
        raise NotImplementedError("list_tags lands in W3.13")

    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("add_dependency lands in W3.11")

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("remove_dependency lands in W3.11")

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blockers lands in W3.11")

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blocked_by_item lands in W3.11")

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        raise NotImplementedError("search lands in W3.13")


__all__ = ["TodoistAdapter"]
