"""AzureDevOpsAdapter: StorageAdapter backed by Azure DevOps Boards + a local SQLite cache."""

from __future__ import annotations

import logging
from pathlib import Path

from notesmcp.adapters.azure.cache import _Cache
from notesmcp.adapters.azure.client import _AzureClient
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery, Project, Tag

logger = logging.getLogger(__name__)

_BACKEND = "azure"


class AzureDevOpsAdapter:
    """Storage adapter writing through to Azure DevOps Boards with a local cache."""

    def __init__(
        self,
        *,
        org: str,
        project: str,
        token: str,
        cache_path: Path,
        request_timeout: float = 30.0,
    ) -> None:
        self._client = _AzureClient(
            org=org, project=project, token=token, request_timeout=request_timeout
        )
        self._cache = _Cache(path=cache_path)
        self._org = org
        self._project = project
        self._done_states: set[str] = set()
        self._done_state: str = "Closed"
        self._open_state: str = "Active"

    async def open(self) -> None:
        await self._cache.open()
        await self._cache.migrate()
        await self._client.open()
        await self._load_states()
        logger.info("azure adapter opened", extra={"org": self._org, "project": self._project})

    async def _load_states(self) -> None:
        resp = await self._client.get("/wit/workitemtypes/Task/states")
        if resp.status_code != 200:
            return  # keep the constructor fallbacks
        states = resp.json().get("value", [])
        done = {s["name"] for s in states if s.get("category") == "Completed"}
        if done:
            self._done_states = done
            self._done_state = next(
                s["name"] for s in states if s.get("category") == "Completed"
            )
        proposed = [s["name"] for s in states if s.get("category") == "Proposed"]
        in_progress = [s["name"] for s in states if s.get("category") == "InProgress"]
        if proposed:
            self._open_state = proposed[0]
        elif in_progress:
            self._open_state = in_progress[0]
        if not self._done_states:
            self._done_states = {"Closed", "Done", "Resolved", "Completed"}

    async def close(self) -> None:
        await self._client.close()
        await self._cache.close()

    async def migrate(self) -> None:
        await self._cache.migrate()

    async def schema_versions(self) -> list[int]:
        return await self._cache.schema_versions()

    # StorageAdapter protocol — not yet implemented -----------------------

    async def sync(self) -> None:
        raise NotImplementedError("sync lands in W4.9")

    async def get_item(self, item_id: ItemId) -> Item:
        raise NotImplementedError("get_item lands in W4.10")

    async def create_item(self, item: Item) -> None:
        raise NotImplementedError("create_item lands in W4.10")

    async def update_item(self, item: Item) -> None:
        raise NotImplementedError("update_item lands in W4.10")

    async def archive_item(self, item_id: ItemId) -> None:
        raise NotImplementedError("archive_item lands in W4.10")

    async def find_items(self, query: ItemQuery) -> list[Item]:
        raise NotImplementedError("find_items lands in W4.10")

    async def get_project(self, project_id: ProjectId) -> Project:
        raise NotImplementedError("get_project lands in W4.11")

    async def create_project(self, project: Project) -> None:
        raise NotImplementedError("create_project lands in W4.11")

    async def update_project(self, project: Project) -> None:
        raise NotImplementedError("update_project lands in W4.11")

    async def archive_project(self, project_id: ProjectId) -> None:
        raise NotImplementedError("archive_project lands in W4.11")

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        raise NotImplementedError("list_projects lands in W4.11")

    async def get_or_create_tag(self, name: str) -> Tag:
        raise NotImplementedError("get_or_create_tag lands in W4.12")

    async def list_tags(self) -> list[Tag]:
        raise NotImplementedError("list_tags lands in W4.12")

    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("add_dependency lands in W4.13")

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        raise NotImplementedError("remove_dependency lands in W4.13")

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blockers lands in W4.13")

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        raise NotImplementedError("list_blocked_by_item lands in W4.13")

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        raise NotImplementedError("search lands in W4.14")


__all__ = ["AzureDevOpsAdapter"]
