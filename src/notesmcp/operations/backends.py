"""Per-backend incremental sync operations.

The ten per-backend sync triggers and status cousins route through
``AggregatorService.sync_source`` when the active service is an aggregator,
or through the single-backend adapter when the service is an ``ItemService``
bound to that backend.

These are MCP-only operations (operator workflow tools, not part of the
HTTP API surface). They use plain Python defaults — no ``Body(...)``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator.provider import SyncResult
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AdapterError
from notesmcp.core.models import SourceName
from notesmcp.core.ports import SyncService
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_source_status
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService


@dataclass(frozen=True, slots=True)
class _BackendDescriptor:
    name: str
    adapter_loader: Callable[[], type]
    error_msg: str
    sync_desc: str
    status_desc: str


def _load_github_adapter() -> type:
    from notesmcp.adapters.github import GitHubAdapter

    return GitHubAdapter


def _load_todoist_adapter() -> type:
    from notesmcp.adapters.todoist import TodoistAdapter

    return TodoistAdapter


def _load_azure_adapter() -> type:
    from notesmcp.adapters.azure import AzureDevOpsAdapter

    return AzureDevOpsAdapter


def _load_notion_adapter() -> type:
    from notesmcp.adapters.notion import NotionAdapter

    return NotionAdapter


def _load_blob_adapter() -> type:
    from notesmcp.adapters.blob.base import BlobAdapter

    return BlobAdapter


_BACKENDS: dict[str, _BackendDescriptor] = {
    SourceName.GITHUB.value: _BackendDescriptor(
        name=SourceName.GITHUB.value,
        adapter_loader=_load_github_adapter,
        error_msg="this tool requires storage_backend=github",
        sync_desc=(
            "Pull updates from the configured GitHub repository into the local "
            "cache. Run this after editing issues outside Claude, or when cached "
            "data feels stale. Idempotent. Only valid when storage_backend=github."
        ),
        status_desc=(
            "Show cache counts (items, milestones, labels), last sync time, and "
            "GitHub rate-limit status. No API call — diagnostic only. Only valid "
            "when storage_backend=github."
        ),
    ),
    SourceName.TODOIST.value: _BackendDescriptor(
        name=SourceName.TODOIST.value,
        adapter_loader=_load_todoist_adapter,
        error_msg="this tool requires storage_backend=todoist",
        sync_desc=(
            "Pull updates from the configured Todoist account into the local cache. "
            "Run this after editing tasks in Todoist directly, or when cached data "
            "feels stale. Idempotent. Only valid when storage_backend=todoist."
        ),
        status_desc=(
            "Show cache counts (items, projects, labels), last sync time, sync "
            "token, and Todoist rate-limit status. No API call — diagnostic only. "
            "Only valid when storage_backend=todoist."
        ),
    ),
    SourceName.AZURE.value: _BackendDescriptor(
        name=SourceName.AZURE.value,
        adapter_loader=_load_azure_adapter,
        error_msg="this tool requires storage_backend=azure",
        sync_desc=(
            "Pull updates from the configured Azure DevOps project into the local "
            "cache. Run after editing work items in Azure Boards directly, or when "
            "cached data feels stale. Idempotent. Only valid when "
            "storage_backend=azure."
        ),
        status_desc=(
            "Show cache counts (items, projects, tags), last sync time, and Azure "
            "DevOps rate-limit status. No API call — diagnostic only. Only valid "
            "when storage_backend=azure."
        ),
    ),
    SourceName.NOTION.value: _BackendDescriptor(
        name=SourceName.NOTION.value,
        adapter_loader=_load_notion_adapter,
        error_msg="this tool requires storage_backend=notion",
        sync_desc=(
            "Pull updates from the configured Notion database into the local cache. "
            "Run after editing pages in Notion directly, or when cached data feels "
            "stale. Idempotent. Only valid when storage_backend=notion."
        ),
        status_desc=(
            "Show cache counts (items, projects, tags), last sync time, and Notion "
            "rate-limit status. No API call — diagnostic only. Only valid when "
            "storage_backend=notion."
        ),
    ),
    "blob": _BackendDescriptor(
        name="blob",
        adapter_loader=_load_blob_adapter,
        error_msg="this tool requires a blob storage backend (dropbox, s3, or gdrive)",
        sync_desc=(
            "Pull the latest dataset from the blob backend (Dropbox, S3, or Google "
            "Drive) into the local cache. Run when another device may have written. "
            "Only valid when storage_backend is dropbox, s3, or gdrive."
        ),
        status_desc=(
            "Show cache counts (items, projects, tags), last sync time, and which "
            "blob store is configured. No API call. Only valid for a blob backend."
        ),
    ),
}


def _require_adapter(svc: ItemService, name: str) -> Any:
    """Return the ItemService's adapter if it's the kind ``name`` needs.

    F15: reads via the public ``svc.adapter`` property, not ``_adapter``.
    """
    descriptor = _BACKENDS[name]
    cls = descriptor.adapter_loader()
    adapter = svc.adapter
    if not isinstance(adapter, cls):
        raise AdapterError(backend=name, message=descriptor.error_msg)
    return adapter


class SingleBackendSyncAdapter:
    """SyncService wrapper around an ItemService bound to one remote adapter.

    Translates ``sync_source(name)`` into the single adapter's ``sync()`` call so
    both single-backend and aggregator deployments share one dispatch path.
    """

    def __init__(self, svc: ItemService) -> None:
        self._svc = svc

    async def sync_source(self, name: str) -> SyncResult:
        adapter = _require_adapter(self._svc, name)
        t0 = datetime.now(UTC)
        await adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return SyncResult(
            items_upserted=0,
            items_deleted=0,
            duration_ms=duration_ms,
            outcome="ok",
            error=None,
        )

    async def sync_all(self) -> dict[str, SyncResult]:
        info = await self._svc.backend_info()
        if not info["is_remote"]:
            return {}
        name = info["backend"]
        if name not in _BACKENDS:
            return {}
        return {name: await self.sync_source(name)}

    async def sync_status(self, name: str) -> dict[str, Any]:
        return await _require_adapter(self._svc, name).sync_status()  # type: ignore[no-any-return]


def _as_sync_service(svc: WriteService) -> SyncService:
    if isinstance(svc, AggregatorService):
        return svc
    return SingleBackendSyncAdapter(svc)


def _result_to_payload(result: SyncResult, *, include_counts: bool) -> dict[str, Any]:
    if include_counts:
        return {
            "ok": result.outcome == "ok",
            "duration_ms": result.duration_ms,
            "items_upserted": result.items_upserted,
            "items_deleted": result.items_deleted,
            "outcome": result.outcome,
            "error": result.error,
        }
    return {"ok": result.outcome == "ok", "duration_ms": result.duration_ms}


async def _dispatch_sync(svc: WriteService, name: str) -> dict[str, Any]:
    sync_svc = _as_sync_service(svc)
    if isinstance(svc, AggregatorService):
        svc.require_source(name)
    result = await sync_svc.sync_source(name)
    return _result_to_payload(result, include_counts=isinstance(svc, AggregatorService))


async def _dispatch_sync_status(svc: WriteService, name: str) -> dict[str, Any]:
    if isinstance(svc, AggregatorService):
        status = await svc.require_source(name).sync_status()
        return serialize_source_status(status)
    return await SingleBackendSyncAdapter(svc).sync_status(name)


def _make_sync_handler(name: str) -> Callable[[WriteService], Awaitable[dict[str, Any]]]:
    async def handler(svc: WriteService) -> dict[str, Any]:
        return await _dispatch_sync(svc, name)

    handler.__name__ = f"{name}_sync"
    handler.__qualname__ = f"{name}_sync"
    handler.__doc__ = f"Pull updates from the configured {name} backend into the local cache."
    return handler


def _make_status_handler(name: str) -> Callable[[WriteService], Awaitable[dict[str, Any]]]:
    async def handler(svc: WriteService) -> dict[str, Any]:
        return await _dispatch_sync_status(svc, name)

    handler.__name__ = f"{name}_sync_status"
    handler.__qualname__ = f"{name}_sync_status"
    handler.__doc__ = f"Show cache counts, last sync time, and rate-limit status for {name}."
    return handler


def _register_backend_operations() -> None:
    for name, desc in _BACKENDS.items():
        sync_handler = _make_sync_handler(name)
        status_handler = _make_status_handler(name)
        # Per-source sync/status are HTTP-only: the MCP surface uses the
        # generic sync(source=...) and sources(detail="status") tools instead
        # (N-004 curation). Kept as HTTP routes so nothing is lost.
        operation(
            name=f"{name}_sync",
            description=desc.sync_desc,
            expose_as_mcp_tool=False,
            path=f"/api/sources/{name}/sync",
            methods=("POST",),
        )(sync_handler)
        operation(
            name=f"{name}_sync_status",
            description=desc.status_desc,
            expose_as_mcp_tool=False,
            path=f"/api/sources/{name}/sync-status",
            methods=("GET",),
        )(status_handler)
        # Module-level aliases so callers (tests, direct importers) can reach
        # the generated handlers by their conventional names.
        globals()[f"{name}_sync"] = sync_handler
        globals()[f"{name}_sync_status"] = status_handler


_register_backend_operations()
