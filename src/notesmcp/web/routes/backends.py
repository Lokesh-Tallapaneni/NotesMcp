"""Per-backend incremental sync operations — HTTP-only.

Ten routes, two per backend (github/todoist/azure/notion/blob):
    POST /api/sources/{name}/sync         → trigger sync
    GET  /api/sources/{name}/sync-status  → cache counts + last sync

MCP-side callers use the generic ``sync(source=...)`` /
``sources(detail="status")`` tools in ``operations/sources.py`` — these
routes stay HTTP-only so nothing on the MCP surface collides on tool names.

Every backend has its own explicit handler pair so a grep for
``/api/sources/github/sync`` finds the code that answers it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.provider import SyncResult
from notesmcp.core.errors import AdapterError
from notesmcp.core.models import SourceName
from notesmcp.core.ports import SyncService
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_source_status
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import (
    AdapterSyncStatusResponse,
    BackendSyncResponse,
    SourceStatusResponse,
)

router = APIRouter(tags=["backends"])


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


# --- GitHub --------------------------------------------------------------


_Svc = Annotated[WriteService, Depends(get_service)]


@router.post("/api/sources/github/sync")
async def github_sync(svc: _Svc) -> BackendSyncResponse:
    from notesmcp.adapters.github import GitHubAdapter

    return await _sync(
        svc, SourceName.GITHUB.value, GitHubAdapter, "this tool requires storage_backend=github"
    )


@router.get("/api/sources/github/sync-status")
async def github_sync_status(svc: _Svc) -> SourceStatusResponse | AdapterSyncStatusResponse:
    from notesmcp.adapters.github import GitHubAdapter

    return await _sync_status(
        svc, SourceName.GITHUB.value, GitHubAdapter, "this tool requires storage_backend=github"
    )


# --- Todoist -------------------------------------------------------------


@router.post("/api/sources/todoist/sync")
async def todoist_sync(svc: _Svc) -> BackendSyncResponse:
    from notesmcp.adapters.todoist import TodoistAdapter

    return await _sync(
        svc,
        SourceName.TODOIST.value,
        TodoistAdapter,
        "this tool requires storage_backend=todoist",
    )


@router.get("/api/sources/todoist/sync-status")
async def todoist_sync_status(svc: _Svc) -> SourceStatusResponse | AdapterSyncStatusResponse:
    from notesmcp.adapters.todoist import TodoistAdapter

    return await _sync_status(
        svc,
        SourceName.TODOIST.value,
        TodoistAdapter,
        "this tool requires storage_backend=todoist",
    )


# --- Azure DevOps --------------------------------------------------------


@router.post("/api/sources/azure/sync")
async def azure_sync(svc: _Svc) -> BackendSyncResponse:
    from notesmcp.adapters.azure import AzureDevOpsAdapter

    return await _sync(
        svc,
        SourceName.AZURE.value,
        AzureDevOpsAdapter,
        "this tool requires storage_backend=azure",
    )


@router.get("/api/sources/azure/sync-status")
async def azure_sync_status(svc: _Svc) -> SourceStatusResponse | AdapterSyncStatusResponse:
    from notesmcp.adapters.azure import AzureDevOpsAdapter

    return await _sync_status(
        svc,
        SourceName.AZURE.value,
        AzureDevOpsAdapter,
        "this tool requires storage_backend=azure",
    )


# --- Notion --------------------------------------------------------------


@router.post("/api/sources/notion/sync")
async def notion_sync(svc: _Svc) -> BackendSyncResponse:
    from notesmcp.adapters.notion import NotionAdapter

    return await _sync(
        svc, SourceName.NOTION.value, NotionAdapter, "this tool requires storage_backend=notion"
    )


@router.get("/api/sources/notion/sync-status")
async def notion_sync_status(svc: _Svc) -> SourceStatusResponse | AdapterSyncStatusResponse:
    from notesmcp.adapters.notion import NotionAdapter

    return await _sync_status(
        svc, SourceName.NOTION.value, NotionAdapter, "this tool requires storage_backend=notion"
    )


# --- Blob (dropbox/s3/gdrive) --------------------------------------------


@router.post("/api/sources/blob/sync")
async def blob_sync(svc: _Svc) -> BackendSyncResponse:
    from notesmcp.adapters.blob.base import BlobAdapter

    return await _sync(
        svc,
        "blob",
        BlobAdapter,
        "this tool requires a blob storage backend (dropbox, s3, or gdrive)",
    )


@router.get("/api/sources/blob/sync-status")
async def blob_sync_status(svc: _Svc) -> SourceStatusResponse | AdapterSyncStatusResponse:
    from notesmcp.adapters.blob.base import BlobAdapter

    return await _sync_status(
        svc,
        "blob",
        BlobAdapter,
        "this tool requires a blob storage backend (dropbox, s3, or gdrive)",
    )


__all__ = ["router"]
