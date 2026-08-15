"""Per-backend incremental sync operations.

Ten HTTP routes (``/api/sources/{name}/sync`` + ``/api/sources/{name}/sync-status``
for each of github/todoist/azure/notion/blob). MCP-side callers use the
generic ``sync(source=...)`` / ``sources(detail="status")`` tools in
``operations/sources.py`` — these routes are HTTP-only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from veloce import APIRouter, Request

from notesmcp.aggregator.provider import SyncResult
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AdapterError
from notesmcp.core.models import SourceName
from notesmcp.core.ports import SyncService
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_source_status

WriteService = AggregatorService | ItemService

router = APIRouter(tags=["backends"])


@dataclass(frozen=True, slots=True)
class _BackendDescriptor:
    name: str
    adapter_loader: Callable[[], type]
    error_msg: str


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
    ),
    SourceName.TODOIST.value: _BackendDescriptor(
        name=SourceName.TODOIST.value,
        adapter_loader=_load_todoist_adapter,
        error_msg="this tool requires storage_backend=todoist",
    ),
    SourceName.AZURE.value: _BackendDescriptor(
        name=SourceName.AZURE.value,
        adapter_loader=_load_azure_adapter,
        error_msg="this tool requires storage_backend=azure",
    ),
    SourceName.NOTION.value: _BackendDescriptor(
        name=SourceName.NOTION.value,
        adapter_loader=_load_notion_adapter,
        error_msg="this tool requires storage_backend=notion",
    ),
    "blob": _BackendDescriptor(
        name="blob",
        adapter_loader=_load_blob_adapter,
        error_msg="this tool requires a blob storage backend (dropbox, s3, or gdrive)",
    ),
}


def _require_adapter(svc: ItemService, name: str) -> Any:
    """Return the ItemService's adapter if it's the kind ``name`` needs."""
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


def _register_backend_routes() -> None:
    """Register per-backend sync + sync-status routes on the module router.

    Each backend gets two routes: POST /api/sources/{name}/sync and
    GET /api/sources/{name}/sync-status. Both are HTTP-only — the MCP surface
    uses the generic sync() / sources() tools that live in operations.sources.
    """
    for backend_name in _BACKENDS:

        async def _sync_handler(request: Request, _name: str = backend_name) -> dict[str, Any]:
            svc: WriteService = request.app.state.service
            return await _dispatch_sync(svc, _name)

        async def _status_handler(
            request: Request, _name: str = backend_name
        ) -> dict[str, Any]:
            svc: WriteService = request.app.state.service
            return await _dispatch_sync_status(svc, _name)

        _sync_handler.__name__ = f"{backend_name}_sync"
        _status_handler.__name__ = f"{backend_name}_sync_status"
        router.post(f"/api/sources/{backend_name}/sync")(_sync_handler)
        router.get(f"/api/sources/{backend_name}/sync-status")(_status_handler)
        # Module-level aliases so tests / direct importers can reach the
        # generated handlers by their conventional names.
        globals()[f"{backend_name}_sync"] = _sync_handler
        globals()[f"{backend_name}_sync_status"] = _status_handler


_register_backend_routes()


__all__ = ["router"]
