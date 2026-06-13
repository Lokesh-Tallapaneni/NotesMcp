from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from notesmcp.adapters.azure import AzureDevOpsAdapter
    from notesmcp.adapters.blob.base import BlobAdapter
    from notesmcp.adapters.github import GitHubAdapter
    from notesmcp.adapters.notion import NotionAdapter
    from notesmcp.adapters.todoist import TodoistAdapter

from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.models import Item, ItemQuery, Project
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.dates import parse_when

logger = logging.getLogger(__name__)


class ToolError(Exception):
    """Errors surfaced from a tool to the MCP transport. Carry stable `code`."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(message)


def _serialize_project(p: Project) -> dict[str, Any]:
    d = asdict(p)
    d["created_at"] = p.created_at.isoformat()
    d["updated_at"] = p.updated_at.isoformat()
    return d


def _serialize_item(item: Item) -> dict[str, Any]:
    d = asdict(item)
    d["tag_ids"] = sorted(d["tag_ids"])  # frozenset -> list
    for k in ("created_at", "updated_at", "done_at", "due_at", "snoozed_until"):
        v = d.get(k)
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


F = TypeVar("F", bound=Callable[..., Awaitable[Any]])


def _wrap_errors(func: F) -> F:
    @functools.wraps(func)
    async def inner(*args: Any, **kwargs: Any) -> Any:
        try:
            return await func(*args, **kwargs)
        except ValidationError as e:
            raise ToolError("validation", str(e), {"field": e.field, "reason": e.reason}) from e
        except NotFoundError as e:
            raise ToolError("not_found", str(e)) from e
        except ConflictError as e:
            raise ToolError("conflict", str(e)) from e
        except CycleError as e:
            raise ToolError("cycle_detected", str(e)) from e
        except BlockedByDependenciesError as e:
            raise ToolError(
                "blocked_by_dependencies",
                str(e),
                {"blocker_ids": list(e.blocker_ids)},
            ) from e
        except AdapterError as e:
            raise ToolError("adapter_error", str(e), {"backend": e.backend}) from e
        except ToolError:
            raise
        except Exception as e:
            logger.exception("unhandled tool error")
            raise ToolError("internal_error", str(e)) from e

    return inner  # type: ignore[return-value]


class Tools:
    """Thin facade over ItemService that maps domain errors to ToolError."""

    def __init__(self, service: ItemService) -> None:
        self._svc = service

    @_wrap_errors
    async def add_item(
        self,
        *,
        title: str | None = None,
        body: str | None = None,
        project_id: str | None = None,
        tags: list[str] | None = None,
        is_task: bool = False,
    ) -> dict[str, Any]:
        item = await self._svc.add_item(
            title=title,
            body=body,
            project_id=project_id,  # type: ignore[arg-type]
            tags=list(tags or ()),
            is_task=is_task,
        )
        return _serialize_item(item)

    @_wrap_errors
    async def update_item(
        self,
        *,
        item_id: str,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
    ) -> dict[str, Any]:
        item = await self._svc.update_item(
            item_id,  # type: ignore[arg-type]
            title=title,
            body=body,
            is_task=is_task,
        )
        return _serialize_item(item)

    @_wrap_errors
    async def set_body(self, *, item_id: str, body: str) -> dict[str, Any]:
        return _serialize_item(await self._svc.set_body(item_id, body))  # type: ignore[arg-type]

    @_wrap_errors
    async def archive_item(self, *, item_id: str) -> dict[str, Any]:
        await self._svc.archive_item(item_id)  # type: ignore[arg-type]
        return {"ok": True}

    @_wrap_errors
    async def mark_done(self, *, item_id: str, force: bool = False) -> dict[str, Any]:
        return _serialize_item(await self._svc.mark_done(item_id, force=force))  # type: ignore[arg-type]

    @_wrap_errors
    async def mark_undone(self, *, item_id: str) -> dict[str, Any]:
        return _serialize_item(await self._svc.mark_undone(item_id))  # type: ignore[arg-type]

    @_wrap_errors
    async def snooze(self, *, item_id: str, until: str) -> dict[str, Any]:
        when = parse_when(until)
        assert when is not None
        return _serialize_item(await self._svc.snooze(item_id, when))  # type: ignore[arg-type]

    @_wrap_errors
    async def set_due(self, *, item_id: str, due: str | None) -> dict[str, Any]:
        return _serialize_item(await self._svc.set_due(item_id, parse_when(due)))  # type: ignore[arg-type]

    @_wrap_errors
    async def add_dependency(self, *, blocker_id: str, blocked_id: str) -> dict[str, Any]:
        await self._svc.add_dependency(blocker_id, blocked_id)  # type: ignore[arg-type]
        return {"ok": True}

    @_wrap_errors
    async def set_project(self, *, item_id: str, project_id: str | None) -> dict[str, Any]:
        return _serialize_item(await self._svc.set_project(item_id, project_id))  # type: ignore[arg-type]

    @_wrap_errors
    async def add_tags(self, *, item_id: str, tags: list[str]) -> dict[str, Any]:
        return _serialize_item(await self._svc.add_tags(item_id, list(tags)))  # type: ignore[arg-type]

    @_wrap_errors
    async def remove_tags(self, *, item_id: str, tags: list[str]) -> dict[str, Any]:
        return _serialize_item(await self._svc.remove_tags(item_id, list(tags)))  # type: ignore[arg-type]

    @_wrap_errors
    async def remove_dependency(self, *, blocker_id: str, blocked_id: str) -> dict[str, Any]:
        await self._svc.remove_dependency(blocker_id, blocked_id)  # type: ignore[arg-type]
        return {"ok": True}

    @_wrap_errors
    async def create_project(self, *, name: str, parent_id: str | None = None) -> dict[str, Any]:
        return _serialize_project(await self._svc.create_project(name, parent_id))  # type: ignore[arg-type]

    @_wrap_errors
    async def rename_project(self, *, project_id: str, name: str) -> dict[str, Any]:
        return _serialize_project(await self._svc.rename_project(project_id, name))  # type: ignore[arg-type]

    @_wrap_errors
    async def move_project(self, *, project_id: str, parent_id: str | None) -> dict[str, Any]:
        return _serialize_project(await self._svc.move_project(project_id, parent_id))  # type: ignore[arg-type]

    @_wrap_errors
    async def archive_project(self, *, project_id: str) -> dict[str, Any]:
        await self._svc.archive_project(project_id)  # type: ignore[arg-type]
        return {"ok": True}

    @_wrap_errors
    async def list_projects(self, *, include_archived: bool = False) -> dict[str, Any]:
        return {
            "projects": [
                _serialize_project(p)
                for p in await self._svc.list_projects(include_archived=include_archived)
            ],
        }

    @_wrap_errors
    async def find_items(
        self,
        *,
        project_id: str | None = None,
        tag_ids: list[str] | None = None,
        is_task: bool | None = None,
        done: bool | None = None,
        due_before: str | None = None,
        due_after: str | None = None,
        include_snoozed: bool = False,
        include_archived: bool = False,
        ready_only: bool = False,
        limit: int = 100,
        offset: int = 0,
        order_by: str = "updated",
        order: str = "desc",
    ) -> dict[str, Any]:
        query = ItemQuery(
            project_id=project_id,  # type: ignore[arg-type]
            tag_ids=frozenset(tag_ids or ()),  # type: ignore[arg-type]
            is_task=is_task,
            done=done,
            due_before=parse_when(due_before) if due_before else None,
            due_after=parse_when(due_after) if due_after else None,
            include_snoozed=include_snoozed,
            include_archived=include_archived,
            ready_only=ready_only,
            limit=limit,
            offset=offset,
            order_by=order_by,  # type: ignore[arg-type]
            order=order,  # type: ignore[arg-type]
        )
        items = await self._svc.find_items(query)
        return {
            "items": [_serialize_item(i) for i in items],
            "truncated": len(items) >= query.limit,
        }

    @_wrap_errors
    async def get_item(self, *, item_id: str) -> dict[str, Any]:
        view = await self._svc.get_item(item_id)  # type: ignore[arg-type]
        return {
            "item": _serialize_item(view.item),
            "project_name": view.project_name,
            "tag_names": list(view.tag_names),
            "blockers": list(view.blockers),
            "blocked_by": list(view.blocked_by),
            "id": view.item.id,
            "title": view.item.title,
        }

    @_wrap_errors
    async def search(self, *, text: str, limit: int = 50) -> dict[str, Any]:
        return {"items": [_serialize_item(i) for i in await self._svc.search(text, limit=limit)]}

    @_wrap_errors
    async def today(self) -> dict[str, Any]:
        buckets = await self._svc.today()
        return {
            "overdue": [_serialize_item(i) for i in buckets.overdue],
            "due_today": [_serialize_item(i) for i in buckets.due_today],
            "snoozed_waking_today": [_serialize_item(i) for i in buckets.snoozed_waking_today],
            "recently_done": [_serialize_item(i) for i in buckets.recently_done],
        }

    @_wrap_errors
    async def inbox(self) -> dict[str, Any]:
        return {"items": [_serialize_item(i) for i in await self._svc.inbox()]}

    @_wrap_errors
    async def review(self, *, since: str) -> dict[str, Any]:
        when = parse_when(since)
        assert when is not None
        b = await self._svc.review(since=when)
        return {
            "created": [_serialize_item(i) for i in b.created],
            "completed": [_serialize_item(i) for i in b.completed],
            "still_open": [_serialize_item(i) for i in b.still_open],
            "stale": [_serialize_item(i) for i in b.stale],
        }

    @_wrap_errors
    async def github_sync(self) -> dict[str, Any]:
        adapter = self._require_github_adapter()
        from datetime import UTC, datetime  # local import keeps top imports clean
        t0 = datetime.now(UTC)
        await adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return {"ok": True, "duration_ms": duration_ms}

    @_wrap_errors
    async def github_sync_status(self) -> dict[str, Any]:
        adapter = self._require_github_adapter()
        return await adapter.sync_status()

    def _require_github_adapter(self) -> GitHubAdapter:
        from notesmcp.adapters.github import GitHubAdapter
        adapter = getattr(self._svc, "_adapter", None)
        if not isinstance(adapter, GitHubAdapter):
            raise AdapterError(
                backend="github",
                message="this tool requires storage_backend=github",
            )
        return adapter

    @_wrap_errors
    async def todoist_sync(self) -> dict[str, Any]:
        adapter = self._require_todoist_adapter()
        from datetime import UTC, datetime
        t0 = datetime.now(UTC)
        await adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return {"ok": True, "duration_ms": duration_ms}

    @_wrap_errors
    async def todoist_sync_status(self) -> dict[str, Any]:
        adapter = self._require_todoist_adapter()
        return await adapter.sync_status()

    def _require_todoist_adapter(self) -> TodoistAdapter:
        from notesmcp.adapters.todoist import TodoistAdapter
        adapter = getattr(self._svc, "_adapter", None)
        if not isinstance(adapter, TodoistAdapter):
            raise AdapterError(
                backend="todoist",
                message="this tool requires storage_backend=todoist",
            )
        return adapter

    @_wrap_errors
    async def azure_sync(self) -> dict[str, Any]:
        adapter = self._require_azure_adapter()
        from datetime import UTC, datetime
        t0 = datetime.now(UTC)
        await adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return {"ok": True, "duration_ms": duration_ms}

    @_wrap_errors
    async def azure_sync_status(self) -> dict[str, Any]:
        adapter = self._require_azure_adapter()
        return await adapter.sync_status()

    def _require_azure_adapter(self) -> AzureDevOpsAdapter:
        from notesmcp.adapters.azure import AzureDevOpsAdapter
        adapter = getattr(self._svc, "_adapter", None)
        if not isinstance(adapter, AzureDevOpsAdapter):
            raise AdapterError(
                backend="azure",
                message="this tool requires storage_backend=azure",
            )
        return adapter

    @_wrap_errors
    async def notion_sync(self) -> dict[str, Any]:
        adapter = self._require_notion_adapter()
        from datetime import UTC, datetime
        t0 = datetime.now(UTC)
        await adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return {"ok": True, "duration_ms": duration_ms}

    @_wrap_errors
    async def notion_sync_status(self) -> dict[str, Any]:
        adapter = self._require_notion_adapter()
        return await adapter.sync_status()

    def _require_notion_adapter(self) -> NotionAdapter:
        from notesmcp.adapters.notion import NotionAdapter
        adapter = getattr(self._svc, "_adapter", None)
        if not isinstance(adapter, NotionAdapter):
            raise AdapterError(
                backend="notion",
                message="this tool requires storage_backend=notion",
            )
        return adapter

    @_wrap_errors
    async def blob_sync(self) -> dict[str, Any]:
        adapter = self._require_blob_adapter()
        from datetime import UTC, datetime
        t0 = datetime.now(UTC)
        await adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return {"ok": True, "duration_ms": duration_ms}

    @_wrap_errors
    async def blob_sync_status(self) -> dict[str, Any]:
        adapter = self._require_blob_adapter()
        return await adapter.sync_status()

    def _require_blob_adapter(self) -> BlobAdapter:
        from notesmcp.adapters.blob.base import BlobAdapter
        adapter = getattr(self._svc, "_adapter", None)
        if not isinstance(adapter, BlobAdapter):
            raise AdapterError(
                backend="blob",
                message="this tool requires a blob storage backend "
                        "(dropbox, s3, or gdrive)",
            )
        return adapter


def build_tools(service: ItemService) -> Tools:
    """Construct a Tools instance bound to the given service."""
    return Tools(service)
