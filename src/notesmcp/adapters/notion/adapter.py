"""NotionAdapter: StorageAdapter backed by a Notion database + a local SQLite cache."""

from __future__ import annotations

import logging
from pathlib import Path

from notesmcp.adapters.notion.cache import _Cache
from notesmcp.adapters.notion.client import _NotionClient
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery, Project, Tag

logger = logging.getLogger(__name__)

_BACKEND = "notion"

_REQUIRED_PROPS: dict[str, dict[str, object]] = {
    "Body": {"rich_text": {}},
    "Done": {"checkbox": {}},
    "Tags": {"multi_select": {}},
    "Project": {"select": {}},
    "Due": {"date": {}},
}


class NotionAdapter:
    """Storage adapter writing through to a Notion database with a local cache."""

    def __init__(
        self,
        *,
        token: str,
        database_id: str,
        cache_path: Path,
        request_timeout: float = 30.0,
    ) -> None:
        self._client = _NotionClient(
            token=token, database_id=database_id, request_timeout=request_timeout
        )
        self._cache = _Cache(path=cache_path)
        self._database_id = database_id
        self._title_prop: str = "Name"

    @property
    def database_id(self) -> str:
        return self._database_id

    async def open(self) -> None:
        await self._cache.open()
        await self._cache.migrate()
        await self._client.open()
        await self._ensure_schema()
        logger.info("notion adapter opened", extra={"database_id": self._database_id})

    async def _ensure_schema(self) -> None:
        resp = await self._client.get(f"/v1/databases/{self._database_id}")
        if resp.status_code != 200:
            return
        props = resp.json().get("properties", {})
        for name, spec in props.items():
            if spec.get("type") == "title":
                self._title_prop = name
                break
        missing = {
            name: spec
            for name, spec in _REQUIRED_PROPS.items()
            if name not in props
        }
        if missing:
            await self._client.patch(
                f"/v1/databases/{self._database_id}",
                json={"properties": missing},
            )

    async def close(self) -> None:
        await self._client.close()
        await self._cache.close()

    async def migrate(self) -> None:
        await self._cache.migrate()

    async def schema_versions(self) -> list[int]:
        return await self._cache.schema_versions()

    async def sync(self) -> None:
        raise NotImplementedError("sync lands in W5.13")

    async def get_item(self, item_id: ItemId) -> Item:
        raise NotImplementedError("get_item lands in W5.10")

    async def create_item(self, item: Item) -> None:
        raise NotImplementedError("create_item lands in W5.11")

    async def update_item(self, item: Item) -> None:
        raise NotImplementedError("update_item lands in W5.11")

    async def archive_item(self, item_id: ItemId) -> None:
        raise NotImplementedError("archive_item lands in W5.11")

    async def find_items(self, query: ItemQuery) -> list[Item]:
        raise NotImplementedError("find_items lands in W5.10")

    async def get_project(self, project_id: ProjectId) -> Project:
        raise NotImplementedError("get_project lands in W5.12")

    async def create_project(self, project: Project) -> None:
        raise NotImplementedError("create_project lands in W5.12")

    async def update_project(self, project: Project) -> None:
        raise NotImplementedError("update_project lands in W5.12")

    async def archive_project(self, project_id: ProjectId) -> None:
        raise NotImplementedError("archive_project lands in W5.12")

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        raise NotImplementedError("list_projects lands in W5.12")

    async def get_or_create_tag(self, name: str) -> Tag:
        raise NotImplementedError("get_or_create_tag lands in W5.12")

    async def list_tags(self) -> list[Tag]:
        raise NotImplementedError("list_tags lands in W5.12")

    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("add_dependency lands in W5.12")

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("remove_dependency lands in W5.12")

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blockers lands in W5.12")

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blocked_by_item lands in W5.12")

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        raise NotImplementedError("search lands in W5.10")


__all__ = ["NotionAdapter"]
