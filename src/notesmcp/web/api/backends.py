"""Per-backend incremental sync operations — HTTP-only.

Two routes per backend in ``_BACKENDS`` (github/todoist/azure/notion/blob):
    POST /api/v1/sources/<backend>/sync         → trigger sync
    GET  /api/v1/sources/<backend>/sync-status  → cache counts + last sync

Each backend gets its own literal path (not ``{name}``), so an unknown backend is a plain 404.
MCP-side callers use the generic ``sync(source=...)`` / ``sources(detail="status")`` tools in
``operations/sources.py``; these routes stay HTTP-only so nothing on the MCP surface collides.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from importlib import import_module
from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.provider import SyncResult
from notesmcp.core.errors import AdapterError
from notesmcp.core.ports import SyncService
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_source_status
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import (
    AdapterSyncStatusResponse,
    BackendSyncResponse,
    SourceStatusResponse,
)

router = APIRouter(prefix="/sources", tags=["backends"])


# --- Dispatch plumbing shared by every per-backend route -----------------


def _require_adapter(svc: ItemService, name: str, adapter_cls: type, error_msg: str) -> Any:
    """Return the ItemService's adapter if it's the right kind for this backend."""
    adapter = svc.adapter
    if not isinstance(adapter, adapter_cls):
        raise AdapterError(backend=name, message=error_msg)
    return adapter


class SingleBackendSyncAdapter:
    """SyncService wrapper around an ItemService bound to one remote adapter.

    Kept so aggregator and single-backend deployments share one dispatch
    path. Each per-backend route below resolves the adapter class lazily
    (import happens inside the handler) to avoid pulling every backend's
    dependency chain at import time.
    """

    def __init__(self, svc: ItemService, adapter: Any) -> None:
        self._svc = svc
        self._adapter = adapter

    async def sync_source(self, name: str) -> SyncResult:
        t0 = datetime.now(UTC)
        await self._adapter.sync()
        duration_ms = int((datetime.now(UTC) - t0).total_seconds() * 1000)
        return SyncResult(
            items_upserted=0,
            items_deleted=0,
            duration_ms=duration_ms,
            outcome="ok",
            error=None,
        )

    async def sync_all(self) -> dict[str, SyncResult]:
        """Single-backend fan-out: sync the one bound adapter under its name."""
        # The name isn't known to the adapter itself (that's the aggregator's
        # dimension), so use the class name minus the "Adapter" suffix as a
        # display label. Consumers only care about the SyncResult value.
        name = type(self._adapter).__name__.removesuffix("Adapter").lower()
        return {name: await self.sync_source(name)}

    async def sync_status(self) -> dict[str, Any]:
        return await self._adapter.sync_status()  # type: ignore[no-any-return]


def _as_sync_service(
    svc: WriteService, name: str, adapter_cls: type, error_msg: str
) -> SyncService | SingleBackendSyncAdapter:
    if isinstance(svc, AggregatorService):
        return svc
    adapter = _require_adapter(svc, name, adapter_cls, error_msg)
    return SingleBackendSyncAdapter(svc, adapter)


def _result_to_payload(result: SyncResult, *, include_counts: bool) -> BackendSyncResponse:
    if include_counts:
        return BackendSyncResponse(
            ok=result.outcome == "ok",
            duration_ms=result.duration_ms,
            items_upserted=result.items_upserted,
            items_deleted=result.items_deleted,
            outcome=result.outcome,
            error=result.error,
        )
    return BackendSyncResponse(ok=result.outcome == "ok", duration_ms=result.duration_ms)


async def _sync(
    svc: WriteService, name: str, adapter_cls: type, error_msg: str
) -> BackendSyncResponse:
    require_scope("admin")  # the same bar as /sources/sync-source
    sync_svc = _as_sync_service(svc, name, adapter_cls, error_msg)
    if isinstance(svc, AggregatorService):
        svc.require_source(name)
    result = await sync_svc.sync_source(name)
    return _result_to_payload(result, include_counts=isinstance(svc, AggregatorService))


async def _sync_status(
    svc: WriteService, name: str, adapter_cls: type, error_msg: str
) -> SourceStatusResponse | AdapterSyncStatusResponse:
    """Aggregator returns the typed SourceStatusResponse; single-backend
    adapters expose their own ``sync_status()`` shape (backend-specific
    fields) wrapped in AdapterSyncStatusResponse — the ``extra="allow"``
    config on that model lets per-backend identity + rate-limit fields
    (github owner/repo/ratelimit_*, azure org/project, notion database_id,
    etc.) ride through without an adapter-specific response model on every
    route.
    """
    if isinstance(svc, AggregatorService):
        status = await svc.require_source(name).sync_status()
        return serialize_source_status(status)
    adapter = _require_adapter(svc, name, adapter_cls, error_msg)
    adapter_payload = await adapter.sync_status()
    return AdapterSyncStatusResponse.model_validate(adapter_payload)


_Svc = Annotated[WriteService, Depends(get_service)]

# backend -> (adapter module, adapter class, error when the deployment is bound to another backend)
_BACKENDS: dict[str, tuple[str, str, str]] = {
    "github": (
        "notesmcp.adapters.github",
        "GitHubAdapter",
        "this tool requires storage_backend=github",
    ),
    "todoist": (
        "notesmcp.adapters.todoist",
        "TodoistAdapter",
        "this tool requires storage_backend=todoist",
    ),
    "azure": (
        "notesmcp.adapters.azure",
        "AzureDevOpsAdapter",
        "this tool requires storage_backend=azure",
    ),
    "notion": (
        "notesmcp.adapters.notion",
        "NotionAdapter",
        "this tool requires storage_backend=notion",
    ),
    "blob": (
        "notesmcp.adapters.blob.base",
        "BlobAdapter",
        "this tool requires a blob storage backend (dropbox, s3, or gdrive)",
    ),
}


def _adapter_class(module: str, cls: str) -> type:
    """Import the adapter class lazily so every backend's dependencies are not loaded at import."""
    loaded: type = getattr(import_module(module), cls)
    return loaded


HANDLERS: dict[str, tuple[Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]]] = {}


def _register(name: str, module: str, cls: str, error_msg: str) -> None:
    async def sync(svc: _Svc) -> BackendSyncResponse:
        return await _sync(svc, name, _adapter_class(module, cls), error_msg)

    async def sync_status(svc: _Svc) -> SourceStatusResponse | AdapterSyncStatusResponse:
        return await _sync_status(svc, name, _adapter_class(module, cls), error_msg)

    HANDLERS[name] = (sync, sync_status)
    handlers: list[tuple[str, Callable[..., Awaitable[Any]], str]] = [
        ("post", sync, f"/{name}/sync"),
        ("get", sync_status, f"/{name}/sync-status"),
    ]
    for method, handler, path in handlers:
        handler.__name__ = f"{name}_{handler.__name__}"
        getattr(router, method)(path)(handler)


for _name, (_module, _cls, _msg) in _BACKENDS.items():
    _register(_name, _module, _cls, _msg)

__all__ = ["HANDLERS", "router"]
