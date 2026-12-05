"""Per-backend incremental sync operations — HTTP-only.

Two routes per backend in ``BACKENDS`` (github/todoist/azure/notion/blob):
    POST /api/v1/sources/<backend>/sync         → trigger sync
    GET  /api/v1/sources/<backend>/sync-status  → cache counts + last sync

Each backend gets its own literal path (not ``{name}``), so an unknown backend is a plain 404.
MCP-side callers use the generic ``sync(source=...)`` / ``sources(detail="status")`` tools in
``operations/sources.py``; these routes stay HTTP-only so nothing on the MCP surface collides.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from veloce import APIRouter, Depends

from notesmcp.operations.serialization import serialize_source_status
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import BackendSyncResponse, SourceStatusResponse

router = APIRouter(prefix="/sources", tags=["backends"])

BACKENDS = ("github", "todoist", "azure", "notion", "blob")


async def _sync(svc: WriteService, name: str) -> BackendSyncResponse:
    require_scope("admin")  # the same bar as /sources/sync-source
    svc.require_source(name)
    result = await svc.sync_source(name)
    return BackendSyncResponse(
        ok=result.outcome == "ok",
        duration_ms=result.duration_ms,
        items_upserted=result.items_upserted,
        items_deleted=result.items_deleted,
        outcome=result.outcome,
        error=result.error,
    )


async def _sync_status(svc: WriteService, name: str) -> SourceStatusResponse:
    return serialize_source_status(await svc.require_source(name).sync_status())


_Svc = Annotated[WriteService, Depends(get_service)]

HANDLERS: dict[str, tuple[Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]]] = {}


def _register(name: str) -> None:
    async def sync(svc: _Svc) -> BackendSyncResponse:
        return await _sync(svc, name)

    async def sync_status(svc: _Svc) -> SourceStatusResponse:
        return await _sync_status(svc, name)

    HANDLERS[name] = (sync, sync_status)
    handlers: list[tuple[str, Callable[..., Awaitable[Any]], str]] = [
        ("post", sync, f"/{name}/sync"),
        ("get", sync_status, f"/{name}/sync-status"),
    ]
    for method, handler, path in handlers:
        handler.__name__ = f"{name}_{handler.__name__}"
        getattr(router, method)(path)(handler)


for _name in BACKENDS:
    _register(_name)

__all__ = ["HANDLERS", "router"]
