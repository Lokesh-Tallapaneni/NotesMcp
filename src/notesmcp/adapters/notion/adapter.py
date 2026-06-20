"""NotionAdapter: StorageAdapter backed by a Notion database + a local SQLite cache."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notesmcp.adapters._http_errors import translate_http_error
from notesmcp.adapters._row_utils import parse_tag_csv as _parse_tag_csv
from notesmcp.adapters.notion._mapping import (
    item_to_properties,
    page_project_name,
    page_tag_names,
    page_to_cache_row,
    project_cache_id,
    tag_cache_id,
)
from notesmcp.adapters.notion._row import (
    item_to_cache_params,
    project_to_cache_params,
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.adapters.notion.cache import _Cache
from notesmcp.adapters.notion.client import _NotionClient
from notesmcp.core.errors import (
    ConfigError,
    ConflictError,
    CycleError,
    NotFoundError,
)
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo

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
        missing = {name: spec for name, spec in _REQUIRED_PROPS.items() if name not in props}
        if missing:
            await self._client.patch(
                f"/v1/databases/{self._database_id}",
                json={"properties": missing},
            )
        # Validate that pre-existing required properties have the expected type.
        # A mismatch (e.g. Project as relation instead of select) silently drops data.
        for name, spec in _REQUIRED_PROPS.items():
            if name in missing:
                continue
            expected = next(iter(spec.keys()))
            actual = props[name].get("type")
            if actual != expected:
                raise ConfigError(
                    f"Notion property {name!r} must be of type {expected!r}; got {actual!r}"
                )

    async def close(self) -> None:
        await self._client.close()
        await self._cache.close()

    async def migrate(self) -> None:
        await self._cache.migrate()

    async def schema_versions(self) -> list[int]:
        return await self._cache.schema_versions()

    async def backend_info(self) -> BackendInfo:
        return {
            "backend": _BACKEND,
            "identity": {"database_id": self._database_id},
            "is_remote": True,
        }

    async def sync(self) -> None:
        # Capture sync_started_at before fetching so edits during sync are not missed next time.
        sync_started_at = datetime.now(UTC).isoformat()
        last = await self._cache.get_sync_state("last_sync_at")
        filter_: dict[str, Any] | None = None
        if last is not None:
            filter_ = {
                "timestamp": "last_edited_time",
                "last_edited_time": {"on_or_after": last},
            }
        pages = await self._client.query_database(self._database_id, filter=filter_)
        for page in pages:
            await self._apply_page(page)
        await self._cache.set_sync_state("last_sync_at", sync_started_at)
        logger.info(
            "notion sync completed",
            extra={"pages": len(pages)},
        )

    async def _apply_page(self, page: dict[str, Any]) -> None:
        row = page_to_cache_row(page, title_prop=self._title_prop)
        nt_id = page["id"]
        existing_id = await self._cache.get_item_id_by_nt_id(nt_id)
        if existing_id is not None:
            row["id"] = existing_id
        # Resolve the Project select value into a cached project.
        project_name = page_project_name(page)
        if project_name is not None:
            pid = project_cache_id(project_name)
            now = datetime.now(UTC).isoformat()
            if await self._cache.get_project_row(pid) is None:
                await self._cache.upsert_project(
                    {
                        "id": pid,
                        "name": project_name,
                        "parent_id": None,
                        "archived": 0,
                        "created_at": now,
                        "updated_at": now,
                    }
                )
            row["project_id"] = pid
        await self._cache.upsert_item_preserving_local(row)
        # Resolve Tags multi_select values into cached tags.
        tag_ids: set[str] = set()
        for name in page_tag_names(page):
            tid = tag_cache_id(name)
            if await self._cache.get_tag_name(tid) is None:
                await self._cache.upsert_tag({"id": tid, "name": name})
            tag_ids.add(tid)
        await self._cache.set_item_tag_ids(row["id"], tag_ids)

    async def get_item(self, item_id: ItemId) -> Item:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = await self._cache.get_item_tag_ids(item_id)
        return row_to_item(row, frozenset(TagId(t) for t in tag_ids))

    # -- private write helpers --

    async def _resolve_project_name(self, project_id: ProjectId | None) -> str | None:
        if project_id is None:
            return None
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return str(row["name"])

    async def _resolve_tag_names(self, tag_ids: frozenset[TagId]) -> list[str]:
        names: list[str] = []
        for tid in tag_ids:
            name = await self._cache.get_tag_name(tid)
            if name is None:
                raise NotFoundError(f"tag {tid} not found")
            names.append(name)
        return names

    async def create_item(self, item: Item) -> None:
        if await self._cache.get_item_row(item.id) is not None:
            raise ConflictError(f"item {item.id} already exists")
        project_name = await self._resolve_project_name(item.project_id)
        tag_names = await self._resolve_tag_names(item.tag_ids)
        properties = item_to_properties(
            item,
            title_prop=self._title_prop,
            project_name=project_name,
            tag_names=tag_names,
        )
        resp = await self._client.post(
            "/v1/pages",
            json={
                "parent": {"database_id": self._database_id},
                "properties": properties,
            },
        )
        if resp.status_code not in (200, 201):
            raise translate_http_error(resp, backend=_BACKEND, what="create page")
        nt_id = str(resp.json()["id"])
        row = item_to_cache_params(item, nt_id=nt_id)
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})

    async def update_item(self, item: Item) -> None:
        current = await self._cache.get_item_row(item.id)
        if current is None:
            raise NotFoundError(f"item {item.id} not found")
        nt_id = str(current["nt_id"])
        project_name = await self._resolve_project_name(item.project_id)
        tag_names = await self._resolve_tag_names(item.tag_ids)
        properties = item_to_properties(
            item,
            title_prop=self._title_prop,
            project_name=project_name,
            tag_names=tag_names,
        )
        resp = await self._client.patch(f"/v1/pages/{nt_id}", json={"properties": properties})
        if resp.status_code not in (200, 201):
            raise translate_http_error(resp, backend=_BACKEND, what="update page")
        row = item_to_cache_params(item, nt_id=nt_id)
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})

    async def archive_item(self, item_id: ItemId) -> None:
        current = await self._cache.get_item_row(item_id)
        if current is None:
            raise NotFoundError(f"item {item_id} not found")
        nt_id = str(current["nt_id"])
        resp = await self._client.patch(f"/v1/pages/{nt_id}", json={"archived": True})
        if resp.status_code not in (200, 201):
            raise translate_http_error(resp, backend=_BACKEND, what="archive page")
        await self._cache.set_item_archived(item_id, True)

    async def find_items(self, query: ItemQuery) -> list[Item]:
        if query.is_task is False:
            return []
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
        return [row_to_item(r, _parse_tag_csv(r["tag_ids_csv"])) for r in rows]

    async def get_project(self, project_id: ProjectId) -> Project:
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return row_to_project(row)

    async def create_project(self, project: Project) -> None:
        if await self._cache.get_project_row(str(project.id)) is not None:
            raise ConflictError(f"project {project.id} already exists")
        if (
            project.parent_id is not None
            and await self._cache.get_project_row(str(project.parent_id)) is None
        ):
            raise NotFoundError(f"parent project {project.parent_id} not found")
        await self._cache.upsert_project(project_to_cache_params(project))

    async def update_project(self, project: Project) -> None:
        if await self._cache.get_project_row(str(project.id)) is None:
            raise NotFoundError(f"project {project.id} not found")
        if project.parent_id is not None and await self._cache.has_project_ancestor_cycle(
            str(project.id), str(project.parent_id)
        ):
            raise CycleError(f"project {project.id} parent would create cycle")
        await self._cache.upsert_project(project_to_cache_params(project))

    async def archive_project(self, project_id: ProjectId) -> None:
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        row["archived"] = 1
        await self._cache.upsert_project(row)

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        rows = await self._cache.list_project_rows(include_archived=include_archived)
        return [row_to_project(r) for r in rows]

    async def get_or_create_tag(self, name: str) -> Tag:
        existing_id = await self._cache.get_tag_id_by_name(name)
        if existing_id is not None:
            return Tag(id=TagId(existing_id), name=name)
        tag_id = f"nt-tag-{name}"
        await self._cache.upsert_tag({"id": tag_id, "name": name})
        return Tag(id=TagId(tag_id), name=name)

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

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        await self._cache.remove_dependency(str(blocker), str(blocked))

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blockers(str(item_id))
        return [ItemId(i) for i in ids]

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        ids = await self._cache.list_blocked_by(str(item_id))
        return [ItemId(i) for i in ids]

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        rows = await self._cache.search_item_rows(text, limit)
        return [row_to_item(r, _parse_tag_csv(r["tag_ids_csv"])) for r in rows]

    async def sync_status(self) -> dict[str, Any]:
        """Diagnostic snapshot of cache state. No API call."""
        base = await self._cache.base_sync_status()
        return {
            "backend": _BACKEND,
            "database_id": self._database_id,
            **base,
            "ratelimit_remaining": self._client.ratelimit_remaining,
            "ratelimit_resets_at": self._client.ratelimit_resets_at,
        }


__all__ = ["NotionAdapter"]
