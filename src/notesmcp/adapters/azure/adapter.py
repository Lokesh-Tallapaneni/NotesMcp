"""AzureDevOpsAdapter: StorageAdapter backed by Azure DevOps Boards + a local SQLite cache."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from notesmcp.adapters._http_errors import translate_http_error
from notesmcp.adapters.azure._mapping import (
    item_to_create_patch,
    item_to_update_patch,
    project_cache_id,
    tag_cache_id,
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
from notesmcp.adapters.row_utils import parse_tag_csv as _parse_tag_csv
from notesmcp.core.errors import (
    AdapterError,
    ConflictError,
    CycleError,
    NotFoundError,
)
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item, ItemQuery, Project, Tag
from notesmcp.core.ports import BackendInfo

logger = logging.getLogger(__name__)

_BACKEND = "azure"
# Azure rejects a WIQL query that matches more than 20,000 work items unless it carries $top.
WIQL_RESULT_CAP = 19_999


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
            self._done_state = "Closed" if "Closed" in done else next(iter(done))
        proposed = [s["name"] for s in states if s.get("category") == "Proposed"]
        in_progress = [s["name"] for s in states if s.get("category") == "InProgress"]
        if proposed:
            self._open_state = proposed[0]
        elif in_progress:
            self._open_state = in_progress[0]
        if not self._done_states:
            self._done_states = {"Closed", "Done", "Resolved", "Completed"}
            self._done_state = "Closed"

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
            existing_id = await self._cache.get_project_id_by_external_id(str(az_node_id))
            row_id = existing_id if existing_id is not None else cache_id
            archived = 0
            if existing_id is not None:
                ex = await self._cache.get_project_row(existing_id)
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
        ids = await self._client.wiql(query, top=WIQL_RESULT_CAP)
        if len(ids) >= WIQL_RESULT_CAP:
            logger.warning(
                "azure_wiql_truncated",
                extra={"cap": WIQL_RESULT_CAP, "hint": "use the azure source for paged sync"},
            )
        if not ids:
            return
        work_items = await self._client.get_work_items(ids)
        project_rows = await self._cache.list_project_rows(include_archived=True)
        path_to_pid = {r["az_path"]: r["id"] for r in project_rows}
        # Prefetch tag name -> id once; new tags discovered below extend the map.
        tag_map = {r["name"]: r["id"] for r in await self._cache.list_tag_rows()}
        for wi in work_items:
            row = workitem_to_cache_row(wi, done_states=self._done_states)
            az_id = int(wi["id"])
            existing_id = await self._cache.get_item_id_by_external_id(str(az_id))
            if existing_id is not None:
                row["id"] = existing_id
            area_path = wi.get("fields", {}).get("System.AreaPath")
            if area_path and area_path in path_to_pid:
                row["project_id"] = path_to_pid[area_path]
            await self._cache.upsert_item_preserving_local(row)
            tag_ids: set[str] = set()
            for name in workitem_tag_names(wi):
                tid = tag_map.get(name)
                if tid is None:
                    tid = tag_cache_id(name)
                    await self._cache.upsert_tag({"id": tid, "name": name})
                    tag_map[name] = tid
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
        tag_names = await self._cache.resolve_tag_names(item.tag_ids)
        ops = item_to_create_patch(item, tag_names=tag_names, area_path=area_path)
        resp = await self._client.post_patch("/wit/workitems/$Task", ops=ops)
        if resp.status_code not in (200, 201):
            raise translate_http_error(resp, backend=_BACKEND, what="create work item")
        body = resp.json()
        az_id = int(body["id"])
        created_state = body.get("fields", {}).get("System.State", self._open_state)
        close_error: Exception | None = None
        state = created_state
        if item.done:
            try:
                patch_resp = await self._client.patch_json_patch(
                    f"/wit/workitems/{az_id}",
                    ops=[{"op": "add", "path": "/fields/System.State", "value": self._done_state}],
                )
            except AdapterError as exc:
                close_error = exc
                patch_resp = None
            if patch_resp is not None and patch_resp.status_code not in (200, 201):
                close_error = translate_http_error(
                    patch_resp, backend=_BACKEND, what="close work item"
                )
            elif patch_resp is not None:
                state = self._done_state
        # The remote work item exists now: cache it before surfacing a failed close, so a retry
        # finds the row (ConflictError) instead of creating a duplicate work item.
        closed = item.done and close_error is None
        row = item_to_cache_params(
            item,
            az_id=az_id,
            state=state,
            done=closed,
            closed_at=item.done_at if closed else None,
        )
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})
        if close_error is not None:
            raise close_error

    async def update_item(self, item: Item) -> None:
        current = await self._cache.get_item_row(item.id)
        if current is None:
            raise NotFoundError(f"item {item.id} not found")
        az_id = int(current["az_id"])
        area_path = await self._resolve_area_path(item.project_id)
        tag_names = await self._cache.resolve_tag_names(item.tag_ids)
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
        if resp.status_code not in (200, 201):
            raise translate_http_error(resp, backend=_BACKEND, what="update work item")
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
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project {project_id} not found")
        return row_to_project(row)

    async def create_project(self, project: Project) -> None:
        if await self._cache.get_project_row(str(project.id)) is not None:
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
        if resp.status_code not in (200, 201):
            raise translate_http_error(resp, backend=_BACKEND, what="create area node")
        node = resp.json()
        az_node_id = int(node["id"])
        row = project_to_cache_params(project, az_node_id=az_node_id, az_path=az_path)
        await self._cache.upsert_project(row)

    async def update_project(self, project: Project) -> None:
        if project.parent_id is not None and await self._cache.has_project_ancestor_cycle(
            str(project.id), str(project.parent_id)
        ):
            raise CycleError(f"project {project.id} parent would create cycle")
        az_path = await self._cache.get_project_az_path(project.id)
        if az_path is None:
            raise NotFoundError(f"project {project.id} not found")
        prefix = f"{self._project}\\"
        sub_path = az_path[len(prefix) :] if az_path.startswith(prefix) else az_path
        resp = await self._client.patch_json(
            f"/wit/classificationnodes/areas/{sub_path}",
            json={"name": project.name},
        )
        if resp.status_code not in (200, 201):
            raise translate_http_error(resp, backend=_BACKEND, what="update area node")
        az_node_id = await self._cache.get_project_az_node_id(project.id)
        if az_node_id is None:
            # F13: post-write invariant → explicit AdapterError.
            raise AdapterError(
                backend=_BACKEND,
                message=f"project {project.id} lost its az_node_id between update and read-back",
            )
        parent_path = az_path.rsplit("\\", 1)[0]
        new_az_path = f"{parent_path}\\{project.name}"
        row = project_to_cache_params(project, az_node_id=az_node_id, az_path=new_az_path)
        await self._cache.upsert_project(row)

    async def archive_project(self, project_id: ProjectId) -> None:
        if await self._cache.get_project_row(str(project_id)) is None:
            raise NotFoundError(f"project {project_id} not found")
        await self._cache.set_project_archived(str(project_id), True)

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        rows = await self._cache.list_project_rows(include_archived=include_archived)
        return [row_to_project(r) for r in rows]

    async def get_or_create_tag(self, name: str) -> Tag:
        existing_id = await self._cache.get_tag_id_by_name(name)
        if existing_id is not None:
            return Tag(id=TagId(existing_id), name=name)
        tag_id = tag_cache_id(name)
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
        base = await self._cache.base_sync_status()
        return {
            "backend": _BACKEND,
            "org": self._org,
            "project": self._project,
            **base,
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

    # _resolve_tag_names hoisted to PerBackendSqliteCache.resolve_tag_names (F19)


__all__ = ["AzureDevOpsAdapter"]
