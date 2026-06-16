from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from notesmcp.adapters.azure import AzureDevOpsAdapter
    from notesmcp.adapters.blob.base import BlobAdapter
    from notesmcp.adapters.github import GitHubAdapter
    from notesmcp.adapters.notion import NotionAdapter
    from notesmcp.adapters.todoist import TodoistAdapter

from notesmcp.aggregator.errors import ReadOnlyError
from notesmcp.aggregator.provider import SourceCard, SourceStatus, SyncResult
from notesmcp.aggregator.service import AgentContext, AggregatorService, BulkResult
from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.models import ItemQuery
from notesmcp.core.services import ItemService
from notesmcp.credentials.errors import NotConfiguredError
from notesmcp.mcp_server.dates import parse_when
from notesmcp.serialization import serialize_item, serialize_project

# Either service satisfies the surface that Tools and dual-exposed routes use.
WriteService = ItemService | AggregatorService

# Re-exported under the old underscore-prefixed names so existing internal
# callers (web/app.py, tests) keep working until the next major version.
_serialize_item = serialize_item
_serialize_project = serialize_project

logger = logging.getLogger(__name__)


def _card_to_dict(c: SourceCard) -> dict[str, Any]:
    return {
        "name": c.name,
        "identity": c.identity,
        "is_remote": c.is_remote,
        "items_total": c.items_total,
        "assigned_to_me": c.assigned_to_me,
        "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
        "last_sync_age_secs": c.last_sync_age_secs,
        "health": c.health,
        "error": c.error,
    }


def _status_to_dict(s: SourceStatus) -> dict[str, Any]:
    return {
        "name": s.name,
        "last_sync_at": s.last_sync_at.isoformat() if s.last_sync_at else None,
        "items_cached": s.items_cached,
        "ratelimit_remaining": s.ratelimit_remaining,
        "ratelimit_resets_at": s.ratelimit_resets_at.isoformat() if s.ratelimit_resets_at else None,
        "last_error": s.last_error,
        "next_retry_after": s.next_retry_after.isoformat() if s.next_retry_after else None,
    }


def _agent_context_to_dict(ctx: AgentContext) -> dict[str, Any]:
    return {
        "generated_at": ctx.generated_at,
        "overdue": [serialize_item(i) for i in ctx.overdue],
        "due_today": [serialize_item(i) for i in ctx.due_today],
        "snoozed_waking_today": [serialize_item(i) for i in ctx.snoozed_waking_today],
        "recently_done": [serialize_item(i) for i in ctx.recently_done],
        "inbox": [serialize_item(i) for i in ctx.inbox],
        "assigned_to_me": [serialize_item(i) for i in ctx.assigned_to_me],
        "stale": [serialize_item(i) for i in ctx.stale],
        "sources": [_card_to_dict(c) for c in ctx.sources],
        "counts": {
            "overdue": ctx.counts.overdue,
            "due_today": ctx.counts.due_today,
            "inbox": ctx.counts.inbox,
            "assigned_to_me": ctx.counts.assigned_to_me,
            "stale": ctx.counts.stale,
            "sources_healthy": ctx.counts.sources_healthy,
            "sources_amber": ctx.counts.sources_amber,
            "sources_red": ctx.counts.sources_red,
            "sources_grey": ctx.counts.sources_grey,
        },
        "partial": ctx.partial,
    }


def _bulk_result_to_dict(r: BulkResult) -> dict[str, Any]:
    return {
        "matched": r.matched,
        "applied": r.applied,
        "skipped": r.skipped,
        "skipped_items": [
            {"item_id": s.item_id, "source": s.source, "reason": s.reason} for s in r.skipped_items
        ],
        "duration_ms": r.duration_ms,
    }


def _sync_result_to_dict(r: SyncResult) -> dict[str, Any]:
    return {
        "items_upserted": r.items_upserted,
        "items_deleted": r.items_deleted,
        "duration_ms": r.duration_ms,
        "outcome": r.outcome,
        "error": r.error,
    }


def _query_from_dict(q: dict[str, Any]) -> tuple[ItemQuery, str | None]:
    """Build an ItemQuery from the same dict shape `find_items` accepts.

    Returns (query, source). `source` is not an `ItemQuery` field — it's a
    separate kwarg on the aggregator's find/bulk methods.
    """
    due_before = q.get("due_before")
    due_after = q.get("due_after")
    source = q.get("source")
    query = ItemQuery(
        project_id=q.get("project_id"),
        tag_ids=frozenset(q.get("tag_ids") or ()),
        is_task=q.get("is_task"),
        done=q.get("done"),
        due_before=parse_when(due_before) if due_before else None,
        due_after=parse_when(due_after) if due_after else None,
        include_snoozed=bool(q.get("include_snoozed", False)),
        include_archived=bool(q.get("include_archived", False)),
        ready_only=bool(q.get("ready_only", False)),
        limit=int(q.get("limit", 100)),
        offset=int(q.get("offset", 0)),
        order_by=q.get("order_by", "updated"),
        order=q.get("order", "desc"),
    )
    return query, source


class ToolError(Exception):
    """Errors surfaced from a tool to the MCP transport. Carry stable `code`."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(message)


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
        except ReadOnlyError as e:
            raise ToolError(
                "read_only",
                str(e),
                {"source": e.source, "item_id": e.item_id},
            ) from e
        except NotConfiguredError as e:
            raise ToolError(
                "source_not_configured",
                str(e),
                {"source": e.source},
            ) from e
        except ToolError:
            raise
        except Exception as e:
            logger.exception("unhandled tool error")
            raise ToolError("internal_error", str(e)) from e

    return inner  # type: ignore[return-value]


class Tools:
    """Thin facade over the write service that maps domain errors to ToolError."""

    def __init__(self, service: WriteService) -> None:
        self._svc = service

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
        source: str | None = None,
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
        if source is not None and isinstance(self._svc, AggregatorService):
            items = await self._svc.find_items(query, source=source)
        else:
            items = await self._svc.find_items(query)
        return {
            "items": [_serialize_item(i) for i in items],
            "truncated": len(items) >= query.limit,
        }

    @_wrap_errors
    async def search(
        self, *, text: str, limit: int = 50, source: str | None = None
    ) -> dict[str, Any]:
        if source is not None and isinstance(self._svc, AggregatorService):
            items = await self._svc.search(text, limit=limit, source=source)
        else:
            items = await self._svc.search(text, limit=limit)
        return {"items": [_serialize_item(i) for i in items]}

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
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync("github")
        return await self._adapter_sync("github", self._require_github_adapter())

    @_wrap_errors
    async def github_sync_status(self) -> dict[str, Any]:
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync_status("github")
        return await self._require_github_adapter().sync_status()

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
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync("todoist")
        return await self._adapter_sync("todoist", self._require_todoist_adapter())

    @_wrap_errors
    async def todoist_sync_status(self) -> dict[str, Any]:
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync_status("todoist")
        return await self._require_todoist_adapter().sync_status()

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
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync("azure")
        return await self._adapter_sync("azure", self._require_azure_adapter())

    @_wrap_errors
    async def azure_sync_status(self) -> dict[str, Any]:
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync_status("azure")
        return await self._require_azure_adapter().sync_status()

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
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync("notion")
        return await self._adapter_sync("notion", self._require_notion_adapter())

    @_wrap_errors
    async def notion_sync_status(self) -> dict[str, Any]:
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync_status("notion")
        return await self._require_notion_adapter().sync_status()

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
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync("blob")
        return await self._adapter_sync("blob", self._require_blob_adapter())

    @_wrap_errors
    async def blob_sync_status(self) -> dict[str, Any]:
        if isinstance(self._svc, AggregatorService):
            return await self._aggregator_sync_status("blob")
        return await self._require_blob_adapter().sync_status()

    def _require_blob_adapter(self) -> BlobAdapter:
        from notesmcp.adapters.blob.base import BlobAdapter

        adapter = getattr(self._svc, "_adapter", None)
        if not isinstance(adapter, BlobAdapter):
            raise AdapterError(
                backend="blob",
                message="this tool requires a blob storage backend (dropbox, s3, or gdrive)",
            )
        return adapter

    async def _adapter_sync(self, backend: str, adapter: Any) -> dict[str, Any]:
        from datetime import UTC, datetime

        t0 = datetime.now(UTC)
        await adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return {"ok": True, "duration_ms": duration_ms}

    async def _aggregator_sync(self, name: str) -> dict[str, Any]:
        assert isinstance(self._svc, AggregatorService)
        if name not in self._svc._sources:
            raise AdapterError(backend=name, message=f"{name} source not configured")
        result = await self._svc.sync_source(name)
        return {
            "ok": result.outcome == "ok",
            "duration_ms": result.duration_ms,
            "items_upserted": result.items_upserted,
            "items_deleted": result.items_deleted,
            "outcome": result.outcome,
            "error": result.error,
        }

    async def _aggregator_sync_status(self, name: str) -> dict[str, Any]:
        assert isinstance(self._svc, AggregatorService)
        if name not in self._svc._sources:
            raise AdapterError(backend=name, message=f"{name} source not configured")
        status = await self._svc._sources[name].sync_status()
        return {
            "name": status.name,
            "last_sync_at": status.last_sync_at.isoformat() if status.last_sync_at else None,
            "items_cached": status.items_cached,
            "ratelimit_remaining": status.ratelimit_remaining,
            "ratelimit_resets_at": (
                status.ratelimit_resets_at.isoformat() if status.ratelimit_resets_at else None
            ),
            "last_error": status.last_error,
            "next_retry_after": (
                status.next_retry_after.isoformat() if status.next_retry_after else None
            ),
        }

    @_wrap_errors
    async def list_tags(self) -> dict[str, Any]:
        tags = await self._svc.list_tags()
        truncated = len(tags) > 200
        # One full scan + in-Python counting; mirrors DashboardService._tag_counts.
        all_items = await self._svc.find_items(
            ItemQuery(limit=10_000, include_archived=True, include_snoozed=True)
        )
        counts: dict[str, int] = {t.id: 0 for t in tags[:200]}
        for item in all_items:
            for tag_id in item.tag_ids:
                if tag_id in counts:
                    counts[tag_id] += 1
        out: list[dict[str, Any]] = [
            {"name": t.name, "item_count": counts[t.id]} for t in tags[:200]
        ]
        out.sort(key=lambda x: x["item_count"], reverse=True)
        return {"tags": out, "truncated": truncated}

    @_wrap_errors
    async def recent_activity(self, limit: int = 10) -> dict[str, Any]:
        events = await self._svc.recent_activity(limit=limit)
        return {
            "events": [
                {
                    "kind": e.kind,
                    "item_id": e.item_id,
                    "title": e.title,
                    "occurred_at": e.occurred_at.isoformat(),
                }
                for e in events
            ]
        }

    @_wrap_errors
    async def ready_to_work(self) -> dict[str, Any]:
        items = await self._svc.ready_to_work()
        return {"items": [_serialize_item(i) for i in items]}

    @_wrap_errors
    async def stale_tasks(self, min_age_days: int = 14) -> dict[str, Any]:
        items = await self._svc.stale_open_tasks(min_age_days=min_age_days)
        return {"items": [_serialize_item(i) for i in items]}

    @_wrap_errors
    async def backend_info(self) -> dict[str, Any]:
        return await self._svc.backend_info()  # type: ignore[return-value]

    @_wrap_errors
    async def list_sources(self) -> dict[str, Any]:
        """List configured sources with identity, item totals, last sync, and health."""
        svc = self._require_aggregator("list_sources")
        cards = await svc.list_sources()
        return {"sources": [_card_to_dict(c) for c in cards]}

    @_wrap_errors
    async def source_status(self, *, name: str) -> dict[str, Any]:
        """Per-source diagnostic snapshot. No API call."""
        svc = self._require_aggregator("source_status")
        self._require_source(svc, name)
        status = await svc.source_status(name)
        return _status_to_dict(status)

    @_wrap_errors
    async def sync_source(self, *, name: str) -> dict[str, Any]:
        """Manually trigger a sync for one source."""
        svc = self._require_aggregator("sync_source")
        self._require_source(svc, name)
        result = await svc.sync_source(name)
        return _sync_result_to_dict(result)

    @_wrap_errors
    async def sync_all(self) -> dict[str, Any]:
        """Fan-out sync across every configured remote source."""
        svc = self._require_aggregator("sync_all")
        results = await svc.sync_all()
        return {"results": {n: _sync_result_to_dict(r) for n, r in results.items()}}

    @_wrap_errors
    async def source_health_check(self, *, name: str) -> dict[str, Any]:
        """Force a live health check on one source."""
        svc = self._require_aggregator("source_health_check")
        self._require_source(svc, name)
        hc = await svc.source_health_check(name)
        return {"healthy": hc.healthy, "latency_ms": hc.latency_ms, "exc_class": hc.exc_class}

    @_wrap_errors
    async def agent_context(self) -> dict[str, Any]:
        """One-shot LLM briefing across overdue / due-today / assigned / inbox / stale + sources.

        Use this as the FIRST call when answering "what's on my plate" — saves chaining
        today + inbox + find_assigned_to_me + stale_tasks + list_sources and deduping client-side.
        """
        svc = self._require_aggregator("agent_context")
        ctx = await svc.agent_context()
        return _agent_context_to_dict(ctx)

    @_wrap_errors
    async def find_assigned_to_me(self, *, source: str | None = None) -> dict[str, Any]:
        """Items where assigned_to_me=True (across all sources or one)."""
        svc = self._require_aggregator("find_assigned_to_me")
        if source is not None:
            self._require_source(svc, source)
        items = await svc.find_assigned_to_me(source=source)
        return {"items": [_serialize_item(i) for i in items]}

    @_wrap_errors
    async def bulk_snooze(self, *, query: dict[str, Any], until: str) -> dict[str, Any]:
        """Snooze every item matching `query` until `until`. Skips read-only items per-item."""
        svc = self._require_aggregator("bulk_snooze")
        when = parse_when(until)
        if when is None:
            raise ValidationError(field="until", reason="must not be null")
        q, source = _query_from_dict(query)
        result = await svc.bulk_snooze(query=q, until=when, source=source)
        return _bulk_result_to_dict(result)

    @_wrap_errors
    async def bulk_archive(self, *, query: dict[str, Any]) -> dict[str, Any]:
        """Archive every item matching `query`. Skips read-only items per-item."""
        svc = self._require_aggregator("bulk_archive")
        q, source = _query_from_dict(query)
        result = await svc.bulk_archive(query=q, source=source)
        return _bulk_result_to_dict(result)

    @_wrap_errors
    async def bulk_tag(
        self,
        *,
        query: dict[str, Any],
        add: list[str] | None = None,
        remove: list[str] | None = None,
    ) -> dict[str, Any]:
        """Add and/or remove tags on every item matching `query`. Skips read-only items per-item."""
        svc = self._require_aggregator("bulk_tag")
        q, source = _query_from_dict(query)
        result = await svc.bulk_tag(
            query=q,
            add=tuple(add or ()),
            remove=tuple(remove or ()),
            source=source,
        )
        return _bulk_result_to_dict(result)

    def _require_aggregator(self, tool: str) -> AggregatorService:
        if not isinstance(self._svc, AggregatorService):
            raise AdapterError(
                backend="multi",
                message=f"{tool} requires multi-source aggregator",
            )
        return self._svc

    @staticmethod
    def _require_source(svc: AggregatorService, name: str) -> None:
        if name not in svc._sources:
            raise AdapterError(backend=name, message=f"{name} source not configured")


def build_tools(service: WriteService) -> Tools:
    """Construct a Tools instance bound to the given service."""
    return Tools(service)
