"""Per-source incremental sync operations — HTTP-only.

    POST /api/v1/sources/{name}/sync         → trigger sync
    GET  /api/v1/sources/{name}/sync-status  → cache counts + last sync

``name`` is any registered remote provider or provider family (the legacy ``blob``), so a new
provider gets both routes with no edit here; any other name is a 404. MCP-side callers use the
generic ``sync(source=...)`` / ``sources(detail="status")`` tools in ``web/api/sources.py``;
these routes stay HTTP-only so nothing on the MCP surface collides.
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends

from notesmcp.core.errors import NotFoundError
from notesmcp.core.models import LOCAL_SOURCE
from notesmcp.registry import lookup
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.schemas import BackendSyncResponse, SourceStatusResponse
from notesmcp.web.serialization import serialize_source_status

router = APIRouter(prefix="/sources", tags=["backends"])

_Svc = Annotated[WriteService, Depends(get_service)]


def _require_remote_name(name: str) -> None:
    families = {lookup.family(n) for n in lookup.names()}
    if name == LOCAL_SOURCE or name not in families | set(lookup.names()):
        raise NotFoundError(f"no remote source named {name!r}")


@router.post("/{name}/sync")
async def source_sync(svc: _Svc, name: str) -> BackendSyncResponse:
    """Sync one remote source now and report what it changed."""
    _require_remote_name(name)
    require_scope("admin")  # the same bar as /sources/sync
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


@router.get("/{name}/sync-status")
async def source_sync_status(svc: _Svc, name: str) -> SourceStatusResponse:
    """One remote source's cache counts and last sync, without calling the provider."""
    _require_remote_name(name)
    return serialize_source_status(await svc.require_source(name).sync_status())


__all__ = ["router", "source_sync", "source_sync_status"]
