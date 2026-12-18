"""API keys as a resource (HTTP only; the Agents and Connect pages read them)."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.services import agents as service
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import ConnectedKeysResponse

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("/connected", dependencies=[needs_scope("admin")])
async def api_connected_keys(
    agg: Agg,
    limit: int = 100,
    cursor: str | None = None,
) -> ConnectedKeysResponse:
    """Active API keys with their scope, last use and last change (who is connected)."""
    return ConnectedKeysResponse.model_validate(await service.connected_keys(agg, limit, cursor))


__all__ = ["router"]
