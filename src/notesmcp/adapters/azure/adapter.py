"""AzureDevOpsAdapter: StorageAdapter backed by Azure DevOps Boards + a local SQLite cache."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from notesmcp.adapters.azure._mapping import (
    item_to_create_patch,
    item_to_update_patch,
    project_cache_id,
    workitem_tag_names,
    workitem_to_cache_row,
)
from notesmcp.adapters.azure._row import (
    item_to_cache_params,
    project_to_cache_params,
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.adapters.azure.cache import _Cache
from notesmcp.adapters.azure.client import _AzureClient
from notesmcp.core.errors import (
    AdapterError,
    ConfigError,
    ConflictError,
    CycleError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo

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
            self._done_state = next(s["name"] for s in states if s.get("category") == "Completed")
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

    async def backend_info(self) -> BackendInfo:
        return {
            "backend": _BACKEND,
            "identity": {"org": self._org, "project": self._project},
            "is_remote": True,
        }

    # Sync -------------------------------------------------------------------

    async def sync(self) -> None:
        await self._sync_areas()
        await self._sync_workitems()
        await self._cache.set_sync_state("last_sync_at", datetime.now(UTC).isoformat())
        logger.info(
            "azure sync completed",
            extra={"ratelimit_remaining": self._client.ratelimit_remaining},
        )

    async def _sync_areas(self) -> None:
        resp = await self._client.get("/wit/classificationnodes/areas", params={"$depth": 10})
        if resp.status_code != 200:
            return
        root = resp.json()
        now = datetime.now(UTC).isoformat()
        queue: list[tuple[dict[str, Any], str, str | None]] = [
            (child, self._project, None) for child in root.get("children", [])
        ]
        while queue:
            node, parent_path, parent_cache_id = queue.pop(0)
            az_node_id = int(node["id"])
            name = node["name"]
            az_path = f"{parent_path}\\{name}"
            cache_id = project_cache_id(az_node_id)
            existing_id = await self._cache.get_project_id_by_az_node_id(az_node_id)
            row_id = existing_id if existing_id is not None else cache_id
            archived = 0
            if existing_id is not None:
                rows = await self._cache.list_project_rows(include_archived=True)
                ex = next((r for r in rows if r["id"] == existing_id), None)
                if ex is not None:
                    archived = ex["archived"]
            await self._cache.upsert_project(
                {
                    "id": row_id,
                    "az_node_id": az_node_id,
                    "az_path": az_path,
                    "name": name,
                    "parent_id": parent_cache_id,
                    "archived": archived,
                    "created_at": now,
                    "updated_at": now,
                }
            )
            for child in node.get("children", []):
                queue.append((child, az_path, row_id))

    async def _sync_workitems(self) -> None:
        last = await self._cache.get_sync_state("last_sync_at")
        query = "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project"
        if last is not None:
            query += f" AND [System.ChangedDate] >= '{last}'"
        query += " ORDER BY [System.ChangedDate] ASC"
        ids = await self._client.wiql(query)
        if not ids:
            return
        work_items = await self._client.get_work_items(ids)
        project_rows = await self._cache.list_project_rows(include_archived=True)
        path_to_pid = {r["az_path"]: r["id"] for r in project_rows}
        for wi in work_items:
            row = workitem_to_cache_row(wi, done_states=self._done_states)
            az_id = int(wi["id"])
            existing_id = await self._cache.get_item_id_by_az_id(az_id)
            if existing_id is not None:
                row["id"] = existing_id
                existing_row = await self._cache.get_item_row(existing_id)
                if existing_row is not None:
                    row["due_at"] = existing_row["due_at"]
                    row["snoozed_until"] = existing_row["snoozed_until"]
                    row["archived"] = existing_row["archived"]
            area_path = wi.get("fields", {}).get("System.AreaPath")
            if area_path and area_path in path_to_pid:
                row["project_id"] = path_to_pid[area_path]
            await self._cache.upsert_item(row)
            tag_ids: set[str] = set()
            for name in workitem_tag_names(wi):
                tid = await self._cache.get_tag_id_by_name(name)
                if tid is None:
                    tid = f"az-tag-{name}"
                    await self._cache.upsert_tag({"id": tid, "name": name})
                tag_ids.add(tid)
            await self._cache.set_item_tag_ids(row["id"], tag_ids)

    async def get_item(self, item_id: ItemId) -> Item:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = await self._cache.get_item_tag_ids(item_id)
        return row_to_item(row, frozenset(TagId(t) for t in tag_ids))

    async def create_item(self, item: Item) -> None:
        if await self._cache.get_item_row(item.id) is not None:
            raise ConflictError(f"item {item.id} already exists")
        area_path = await self._resolve_area_path(item.project_id)
        tag_names = await self._resolve_tag_names(item.tag_ids)
        ops = item_to_create_patch(item, tag_names=tag_names, area_path=area_path)
        resp = await self._client.post_patch("/wit/workitems/$Task", ops=ops)
        self._check_write_status(resp, "create work item")
        body = resp.json()
        az_id = int(body["id"])
        created_state = body.get("fields", {}).get("System.State", self._open_state)
        if item.done:
            patch_resp = await self._client.patch_json_patch(
                f"/wit/workitems/{az_id}",
                ops=[{"op": "add", "path": "/fields/System.State", "value": self._done_state}],
            )
            self._check_write_status(patch_resp, "close work item")
            state = self._done_state
        else:
            state = created_state
        row = item_to_cache_params(
            item,
            az_id=az_id,
            state=state,
            done=item.done,
            closed_at=item.done_at if item.done else None,
        )
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})

    async def update_item(self, item: Item) -> None:
        current = await self._cache.get_item_row(item.id)
        if current is None:
            raise NotFoundError(f"item {item.id} not found")
        az_id = int(current["az_id"])
        area_path = await self._resolve_area_path(item.project_id)
        tag_names = await self._resolve_tag_names(item.tag_ids)
        currently_done = bool(current["done"])
        state_to_set: str | None = None
        if item.done and not currently_done:
            state_to_set = self._done_state
        elif not item.done and currently_done:
            state_to_set = self._open_state
        ops = item_to_update_patch(
            item,
            tag_names=tag_names,
            area_path=area_path,
            state=state_to_set,
        )
        resp = await self._client.patch_json_patch(f"/wit/workitems/{az_id}", ops=ops)
        self._check_write_status(resp, "update work item")
        new_state = state_to_set if state_to_set is not None else current["state"]
        row = item_to_cache_params(
            item,
            az_id=az_id,
            state=new_state,
            done=item.done,
            closed_at=item.done_at if item.done else None,
        )
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})

    async def archive_item(self, item_id: ItemId) -> None:
        if await self._cache.get_item_row(item_id) is None:
            raise NotFoundError(f"item {item_id} not found")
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
        rows = await self._cache.list_project_rows(include_archived=True)
        for r in rows:
            if r["id"] == project_id:
                return row_to_project(r)
        raise NotFoundError(f"project {project_id} not found")

    async def create_project(self, project: Project) -> None:
        existing = await self._cache.list_project_rows(include_archived=True)
        if any(r["id"] == project.id for r in existing):
            raise ConflictError(f"project {project.id} already exists")
        parent_sub_path = ""
        if project.parent_id is not None:
            parent_az_path = await self._cache.get_project_az_path(project.parent_id)
            if parent_az_path is None:
                raise NotFoundError(f"parent project {project.parent_id} not found")
            prefix = f"{self._project}\\"
            parent_sub = (
                parent_az_path[len(prefix) :]
                if parent_az_path.startswith(prefix)
                else parent_az_path
            )
            parent_sub_path = parent_sub
            az_path = f"{parent_az_path}\\{project.name}"
        else:
            az_path = f"{self._project}\\{project.name}"
        post_path = f"/wit/classificationnodes/areas/{parent_sub_path}".rstrip("/")
        resp = await self._client.post_json(post_path, json={"name": project.name})
        self._check_write_status(resp, "create area node")
        node = resp.json()
        az_node_id = int(node["id"])
        row = project_to_cache_params(project, az_node_id=az_node_id, az_path=az_path)
        await self._cache.upsert_project(row)

    async def update_project(self, project: Project) -> None:
        if project.parent_id is not None:
            cursor: str | None = str(project.parent_id)
            seen: set[str] = set()
            rows = await self._cache.list_project_rows(include_archived=True)
            rows_by_id = {r["id"]: r for r in rows}
            while cursor is not None:
                if cursor == str(project.id):
                    raise CycleError(f"project {project.id} parent would create cycle")
                if cursor in seen:
                    break
                seen.add(cursor)
                parent_row = rows_by_id.get(cursor)
                cursor = parent_row.get("parent_id") if parent_row else None
        az_path = await self._cache.get_project_az_path(project.id)
        if az_path is None:
            raise NotFoundError(f"project {project.id} not found")
        prefix = f"{self._project}\\"
        sub_path = az_path[len(prefix) :] if az_path.startswith(prefix) else az_path
        resp = await self._client.patch_json(
            f"/wit/classificationnodes/areas/{sub_path}",
            json={"name": project.name},
        )
        self._check_write_status(resp, "update area node")
        az_node_id = await self._cache.get_project_az_node_id(project.id)
        assert az_node_id is not None
        parent_path = az_path.rsplit("\\", 1)[0]
        new_az_path = f"{parent_path}\\{project.name}"
        row = project_to_cache_params(project, az_node_id=az_node_id, az_path=new_az_path)
        await self._cache.upsert_project(row)

    async def archive_project(self, project_id: ProjectId) -> None:
        rows = await self._cache.list_project_rows(include_archived=True)
        row = next((r for r in rows if r["id"] == project_id), None)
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
        tag_id = f"az-tag-{name}"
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
        """Diagnostic snapshot of cache state and rate-limit. No API call."""
        last_sync = await self._cache.get_sync_state("last_sync_at")
        item_rows = await self._cache.find_item_rows(
            include_archived=True, include_snoozed=True, limit=10_000
        )
        project_rows = await self._cache.list_project_rows(include_archived=True)
        tag_rows = await self._cache.list_tag_rows()
        return {
            "backend": _BACKEND,
            "org": self._org,
            "project": self._project,
            "last_sync_at": last_sync,
            "items_cached": len(item_rows),
            "projects_cached": len(project_rows),
            "tags_cached": len(tag_rows),
            "ratelimit_remaining": self._client.ratelimit_remaining,
            "ratelimit_resets_at": self._client.ratelimit_resets_at,
        }

    # Private helpers --------------------------------------------------------

    async def _resolve_area_path(self, project_id: ProjectId | None) -> str | None:
        if project_id is None:
            return None
        path = await self._cache.get_project_az_path(project_id)
        if path is None:
            raise NotFoundError(f"project {project_id} not found")
        return path

    async def _resolve_tag_names(self, tag_ids: frozenset[TagId]) -> list[str]:
        names: list[str] = []
        for tid in tag_ids:
            name = await self._cache.get_tag_name(tid)
            if name is None:
                raise NotFoundError(f"tag {tid} not found")
            names.append(name)
        return names

    def _check_write_status(self, resp: httpx.Response, what: str) -> None:
        if resp.status_code in (200, 201):
            return
        msg = self._error_msg(resp)
        if resp.status_code == 400:
            raise ValidationError(field="payload", reason=msg)
        if resp.status_code in (401, 403):
            raise ConfigError(f"azure auth failed: {msg}")
        if resp.status_code == 404:
            raise NotFoundError(f"azure: {msg}")
        raise AdapterError(
            backend=_BACKEND,
            message=f"{what} failed: {resp.status_code} {msg}",
        )

    @staticmethod
    def _error_msg(resp: httpx.Response) -> str:
        try:
            data = resp.json()
            if isinstance(data, dict):
                return str(data.get("message", resp.text[:200]))
        except ValueError:
            pass
        return resp.text[:200]


def _parse_tag_csv(value: str) -> frozenset[TagId]:
    if not value:
        return frozenset()
    return frozenset(TagId(t) for t in value.split(","))


__all__ = ["AzureDevOpsAdapter"]
