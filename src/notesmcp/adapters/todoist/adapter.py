"""TodoistAdapter: StorageAdapter backed by Todoist Sync API v9 + a local SQLite cache."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from notesmcp.adapters.todoist._mapping import (
    item_to_add_command_args,
    item_to_cache_row,
    item_to_update_command_args,
    label_to_cache_row,
    priority_tag_for,
    project_to_cache_row,
    section_tag_for,
    synthetic_priority_tag_id,
    synthetic_section_tag_id,
)
from notesmcp.adapters.todoist._row import (
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.adapters.todoist.cache import _Cache
from notesmcp.adapters.todoist.client import _TodoistClient
from notesmcp.core.errors import (
    AdapterError,
    ConflictError,
    CycleError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, ProjectId, TagId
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

    async def sync(self) -> None:
        token = await self._cache.get_sync_state("sync_token") or "*"
        resp = await self._client.sync(
            sync_token=token,
            resource_types=["projects", "items", "labels", "sections"],
        )
        # Order: projects → labels → sections (synthesize tags) → items
        await self._apply_projects(resp.get("projects", []))
        await self._apply_labels(resp.get("labels", []))
        sections_by_td_id = await self._apply_sections(resp.get("sections", []))
        await self._apply_items(resp.get("items", []), sections_by_td_id)
        new_token = resp.get("sync_token")
        if new_token:
            await self._cache.set_sync_state("sync_token", new_token)
        await self._cache.set_sync_state(
            "last_sync_at", datetime.now(UTC).isoformat()
        )
        logger.info(
            "todoist sync completed",
            extra={"ratelimit_remaining": self._client.ratelimit_remaining},
        )

    async def _apply_projects(self, api_projects: list[dict[str, Any]]) -> None:
        for api_project in api_projects:
            if api_project.get("is_deleted"):
                td_id = api_project["id"]
                existing_id = await self._cache.get_project_id_by_td_id(td_id)
                if existing_id is not None:
                    existing_rows = await self._cache.list_project_rows(
                        include_archived=True
                    )
                    existing_row = next(
                        (r for r in existing_rows if r["id"] == existing_id), None
                    )
                    if existing_row is not None:
                        existing_row["archived"] = 1
                        await self._cache.upsert_project(existing_row)
                continue
            row = project_to_cache_row(api_project)
            existing_id = await self._cache.get_project_id_by_td_id(api_project["id"])
            if existing_id is not None:
                row["id"] = existing_id
                existing_rows = await self._cache.list_project_rows(
                    include_archived=True
                )
                existing_row = next(
                    (r for r in existing_rows if r["id"] == existing_id), None
                )
                if existing_row is not None:
                    row["parent_id"] = existing_row.get("parent_id")
            await self._cache.upsert_project(row)

    async def _apply_labels(self, api_labels: list[dict[str, Any]]) -> None:
        for api_label in api_labels:
            if api_label.get("is_deleted"):
                continue
            row = label_to_cache_row(api_label)
            existing_id = await self._cache.get_tag_id_by_name(api_label["name"])
            if existing_id is not None:
                row["id"] = existing_id
            await self._cache.upsert_tag(row)

    async def _apply_sections(
        self, api_sections: list[dict[str, Any]]
    ) -> dict[str, str]:
        """Synthesize section:<name> tags. Returns {section_td_id: tag_id}."""
        result: dict[str, str] = {}
        for api_section in api_sections:
            if api_section.get("is_deleted"):
                continue
            name = api_section["name"]
            tag_id = synthetic_section_tag_id(name)
            await self._cache.upsert_tag({
                "id": tag_id, "td_id": None, "name": section_tag_for(name),
            })
            result[api_section["id"]] = tag_id
        return result

    async def _apply_items(
        self,
        api_items: list[dict[str, Any]],
        sections_by_td_id: dict[str, str],
    ) -> None:
        for api_item in api_items:
            td_id = api_item["id"]
            if api_item.get("is_deleted"):
                existing_id = await self._cache.get_item_id_by_td_id(td_id)
                if existing_id is not None:
                    await self._cache.delete_item(existing_id)
                continue
            row = item_to_cache_row(api_item)
            existing_id = await self._cache.get_item_id_by_td_id(td_id)
            if existing_id is not None:
                row["id"] = existing_id
                existing_row = await self._cache.get_item_row(existing_id)
                if existing_row is not None:
                    row["snoozed_until"] = existing_row["snoozed_until"]
                    row["archived"] = existing_row["archived"]
            if row["project_id"] is not None:
                proj_td_id = api_item.get("project_id")
                if proj_td_id:
                    cached_pid = await self._cache.get_project_id_by_td_id(proj_td_id)
                    if cached_pid is not None:
                        row["project_id"] = cached_pid
            await self._cache.upsert_item(row)
            tag_ids: set[str] = set()
            for label_name in api_item.get("labels", []) or []:
                tid = await self._cache.get_tag_id_by_name(label_name)
                if tid:
                    tag_ids.add(tid)
            prio = api_item.get("priority", 1)
            tag_name = priority_tag_for(prio)
            if tag_name:
                synth_tag_id = synthetic_priority_tag_id(prio)
                await self._cache.upsert_tag({
                    "id": synth_tag_id, "td_id": None, "name": tag_name,
                })
                tag_ids.add(synth_tag_id)
            section_id = api_item.get("section_id")
            if section_id and section_id in sections_by_td_id:
                tag_ids.add(sections_by_td_id[section_id])
            await self._cache.set_item_tag_ids(row["id"], tag_ids)
            await self._cache.remove_subtask_dependencies(row["id"])
            parent_td_id = api_item.get("parent_id")
            if parent_td_id:
                parent_local_id = await self._cache.get_item_id_by_td_id(parent_td_id)
                if parent_local_id is not None and not await self._cache.has_dep_cycle(
                    parent_local_id, row["id"]
                ):
                    await self._cache.add_dependency(
                        parent_local_id, row["id"], source="subtask"
                    )

    async def get_item(self, item_id: ItemId) -> Item:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item {item_id} not found")
        tag_ids = await self._cache.get_item_tag_ids(item_id)
        return row_to_item(row, frozenset(TagId(t) for t in tag_ids))

    async def create_item(self, item: Item) -> None:
        if await self._cache.get_item_row(item.id) is not None:
            raise ConflictError(f"item {item.id} already exists")
        project_td_id = await self._resolve_project_td_id(item.project_id)
        label_names = await self._resolve_label_names(item.tag_ids)
        cmd_uuid = str(uuid4())
        cmd: dict[str, Any] = {
            "type": "item_add",
            "uuid": cmd_uuid,
            "temp_id": item.id,
            "args": item_to_add_command_args(
                item, project_td_id=project_td_id, label_names=label_names
            ),
        }
        resp = await self._client.sync(commands=[cmd])
        self._sync_status_error(resp, cmd_uuid)
        td_id = resp["temp_id_mapping"][item.id]
        api_item = next(
            (i for i in resp.get("items", []) if i["id"] == td_id), None
        )
        if api_item is None:
            raise AdapterError(
                backend=_BACKEND,
                message=f"item_add response missing item with td_id {td_id}",
            )
        row = item_to_cache_row(api_item)
        row["id"] = item.id
        row["project_id"] = item.project_id
        row["due_at"] = item.due_at.isoformat() if item.due_at else None
        row["snoozed_until"] = (
            item.snoozed_until.isoformat() if item.snoozed_until else None
        )
        row["archived"] = 1 if item.archived else 0
        if item.done and not bool(api_item.get("checked")):
            complete_uuid = str(uuid4())
            complete_cmd: dict[str, Any] = {
                "type": "item_complete",
                "uuid": complete_uuid,
                "args": {"id": td_id},
            }
            complete_resp = await self._client.sync(commands=[complete_cmd])
            self._sync_status_error(complete_resp, complete_uuid)
            row["state"] = "closed"
        await self._cache.upsert_item(row)
        await self._cache.set_item_tag_ids(item.id, {str(t) for t in item.tag_ids})

    async def update_item(self, item: Item) -> None:
        current = await self._cache.get_item_row(item.id)
        if current is None:
            raise NotFoundError(f"item {item.id} not found")
        td_id: str = current["td_id"]
        project_td_id = await self._resolve_project_td_id(item.project_id)
        label_names = await self._resolve_label_names(item.tag_ids)
        currently_done = current["state"] == "closed"
        commands: list[dict[str, Any]] = []
        cmd_uuid = str(uuid4())
        commands.append({
            "type": "item_update",
            "uuid": cmd_uuid,
            "args": item_to_update_command_args(
                item,
                td_id=td_id,
                project_td_id=project_td_id,
                label_names=label_names,
            ),
        })
        complete_uuid: str | None = None
        if item.done and not currently_done:
            complete_uuid = str(uuid4())
            commands.append({
                "type": "item_complete",
                "uuid": complete_uuid,
                "args": {"id": td_id},
            })
        elif not item.done and currently_done:
            complete_uuid = str(uuid4())
            commands.append({
                "type": "item_uncomplete",
                "uuid": complete_uuid,
                "args": {"id": td_id},
            })
        resp = await self._client.sync(commands=commands)
        self._sync_status_error(resp, cmd_uuid)
        if complete_uuid is not None:
            self._sync_status_error(resp, complete_uuid)
        api_item = next(
            (i for i in resp.get("items", []) if i["id"] == td_id), None
        )
        if api_item is not None:
            row = item_to_cache_row(api_item)
        else:
            # API may not echo unchanged items; patch the current row.
            row = dict(current)
            row["title"] = item.title
            row["body"] = item.body
        row["id"] = item.id
        row["project_id"] = item.project_id
        row["due_at"] = item.due_at.isoformat() if item.due_at else None
        row["snoozed_until"] = (
            item.snoozed_until.isoformat() if item.snoozed_until else None
        )
        row["archived"] = 1 if item.archived else 0
        if complete_uuid is not None:
            row["state"] = "closed" if item.done else "open"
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
        rows = await self._cache.list_project_rows(include_archived=True)
        if any(r["id"] == project.id for r in rows):
            raise ConflictError(f"project {project.id} already exists")
        parent_td_id: str | None = None
        if project.parent_id is not None:
            parent_td_id = await self._cache.get_project_td_id(project.parent_id)
            if parent_td_id is None:
                raise NotFoundError(f"parent project {project.parent_id} not found")
        cmd_uuid = str(uuid4())
        args: dict[str, Any] = {"name": project.name}
        if parent_td_id is not None:
            args["parent_id"] = parent_td_id
        if project.archived:
            args["is_archived"] = True
        cmd = {
            "type": "project_add",
            "uuid": cmd_uuid,
            "temp_id": project.id,
            "args": args,
        }
        resp = await self._client.sync(commands=[cmd])
        self._sync_status_error(resp, cmd_uuid)
        td_id = resp["temp_id_mapping"][project.id]
        api_project = next(p for p in resp.get("projects", []) if p["id"] == td_id)
        row = project_to_cache_row(api_project)
        row["id"] = project.id
        row["parent_id"] = project.parent_id
        await self._cache.upsert_project(row)

    async def update_project(self, project: Project) -> None:
        if project.parent_id is not None:
            cursor: str | None = str(project.parent_id)
            seen: set[str] = set()
            rows = await self._cache.list_project_rows(include_archived=True)
            rows_by_id = {r["id"]: r for r in rows}
            while cursor is not None:
                if cursor == str(project.id):
                    raise CycleError(
                        f"project {project.id} parent would create cycle"
                    )
                if cursor in seen:
                    break
                seen.add(cursor)
                parent_row = rows_by_id.get(cursor)
                cursor = parent_row.get("parent_id") if parent_row else None
        td_id = await self._cache.get_project_td_id(project.id)
        if td_id is None:
            raise NotFoundError(f"project {project.id} not found")
        cmd_uuid = str(uuid4())
        args: dict[str, Any] = {"id": td_id, "name": project.name}
        cmd = {"type": "project_update", "uuid": cmd_uuid, "args": args}
        resp = await self._client.sync(commands=[cmd])
        self._sync_status_error(resp, cmd_uuid)
        api_project = next(p for p in resp.get("projects", []) if p["id"] == td_id)
        row = project_to_cache_row(api_project)
        row["id"] = project.id
        row["parent_id"] = project.parent_id
        row["archived"] = int(project.archived)
        await self._cache.upsert_project(row)

    async def archive_project(self, project_id: ProjectId) -> None:
        td_id = await self._cache.get_project_td_id(project_id)
        if td_id is None:
            raise NotFoundError(f"project {project_id} not found")
        cmd_uuid = str(uuid4())
        cmd = {"type": "project_archive", "uuid": cmd_uuid, "args": {"id": td_id}}
        resp = await self._client.sync(commands=[cmd])
        self._sync_status_error(resp, cmd_uuid)
        project_match = next(
            (p for p in resp.get("projects", []) if p["id"] == td_id), None
        )
        if project_match is not None:
            row = project_to_cache_row(project_match)
            row["id"] = project_id
            existing = await self._cache.list_project_rows(include_archived=True)
            existing_row = next((r for r in existing if r["id"] == project_id), None)
            row["parent_id"] = existing_row.get("parent_id") if existing_row else None
            await self._cache.upsert_project(row)
        else:
            existing = await self._cache.list_project_rows(include_archived=True)
            existing_row = next((r for r in existing if r["id"] == project_id), None)
            if existing_row is not None:
                existing_row["archived"] = 1
                await self._cache.upsert_project(existing_row)

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        rows = await self._cache.list_project_rows(include_archived=include_archived)
        return [row_to_project(r) for r in rows]

    async def get_or_create_tag(self, name: str) -> Tag:
        existing_id = await self._cache.get_tag_id_by_name(name)
        if existing_id is not None:
            return Tag(id=TagId(existing_id), name=name)
        if name in ("p1", "p2", "p3") or name.startswith("section:"):
            synthetic_id = f"td-tag-{name}"
            await self._cache.upsert_tag({"id": synthetic_id, "td_id": None, "name": name})
            return Tag(id=TagId(synthetic_id), name=name)
        cmd_uuid = str(uuid4())
        cmd = {
            "type": "label_add",
            "uuid": cmd_uuid,
            "temp_id": f"label-{name}",
            "args": {"name": name},
        }
        resp = await self._client.sync(commands=[cmd])
        self._sync_status_error(resp, cmd_uuid)
        td_id = resp["temp_id_mapping"][f"label-{name}"]
        api_label = next(
            (lbl for lbl in resp.get("labels", []) if lbl["id"] == td_id), None
        )
        if api_label is None:
            api_label = {"id": td_id, "name": name}
        row = label_to_cache_row(api_label)
        await self._cache.upsert_tag(row)
        return Tag(id=TagId(row["id"]), name=name)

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
            raise CycleError(
                f"dependency {blocker} -> {blocked} would create a cycle"
            )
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
        sync_token = await self._cache.get_sync_state("sync_token")
        item_rows = await self._cache.find_item_rows(
            include_archived=True, include_snoozed=True, limit=10_000
        )
        project_rows = await self._cache.list_project_rows(include_archived=True)
        tag_rows = await self._cache.list_tag_rows()
        return {
            "backend": _BACKEND,
            "last_sync_at": last_sync,
            "sync_token": sync_token,
            "items_cached": len(item_rows),
            "projects_cached": len(project_rows),
            "labels_cached": len(tag_rows),
            "ratelimit_remaining": self._client.ratelimit_remaining,
            "ratelimit_resets_at": self._client.ratelimit_resets_at,
        }

    # Private helpers --------------------------------------------------------

    async def _resolve_project_td_id(self, project_id: ProjectId | None) -> str | None:
        if project_id is None:
            return None
        td_id = await self._cache.get_project_td_id(project_id)
        if td_id is None:
            raise NotFoundError(f"project {project_id} not found")
        return td_id

    async def _resolve_label_names(self, tag_ids: frozenset[TagId]) -> list[str]:
        names: list[str] = []
        for tid in tag_ids:
            name = await self._cache.get_tag_name(tid)
            if name is None:
                raise NotFoundError(f"tag {tid} not found")
            names.append(name)
        return names

    def _sync_status_error(self, resp: dict[str, Any], cmd_uuid: str) -> None:
        """Raise for a non-ok sync_status entry; no-op if status is ok."""
        status = resp.get("sync_status", {}).get(cmd_uuid)
        if status == "ok" or status is None:
            return
        if not isinstance(status, dict):
            raise AdapterError(
                backend=_BACKEND, message=f"unexpected sync_status: {status}"
            )
        code = status.get("error_code")
        msg = status.get("error", "")
        if code in (22, 25):
            raise NotFoundError(f"todoist: {msg}")
        if code in (8, 15, 28):
            raise ValidationError(field="payload", reason=msg)
        raise AdapterError(
            backend=_BACKEND, message=f"todoist command failed (code {code}): {msg}"
        )


def _parse_tag_csv(value: str) -> frozenset[TagId]:
    if not value:
        return frozenset()
    return frozenset(TagId(t) for t in value.split(","))


__all__ = ["TodoistAdapter"]
