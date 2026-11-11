"""Agents HTML page — peer directory + threaded conversation console.

Companion to the JSON surface in ``notesmcp.web.routes.agent_messaging`` and
the WebSocket push channel in ``notesmcp.web.routes.agents_ws``. Server-side
render seeds the caller's identity + peer roster so the page paints before
any JS runs; the client takes over for thread fetches, composer, ack, and
the WebSocket subscription.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from veloce import APIRouter, Depends, Request, Response

from notesmcp.agents.messaging import list_agents as msg_list_agents
from notesmcp.security import api_keys as ak
from notesmcp.web.deps import WriteService, get_identity, get_service
from notesmcp.web.guards import require_aggregator

router = APIRouter(tags=["agents"])


@router.get("/agents")
async def agents_page(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
) -> Response:
    """Full-bleed agent-messaging console."""
    agg = require_aggregator(svc, what="agents_page")
    my_prefix = get_identity(request)
    all_agents = await msg_list_agents(agg.cache)
    me = next((a for a in all_agents if a.prefix == my_prefix), None)
    peers = [a for a in all_agents if a.prefix != my_prefix]
    changes = await agg.cache.last_change_by_actor()
    connected = [
        {
            "label": key.label,
            "prefix": key.prefix,
            "scope": key.scope,
            "last_used_at": key.last_used_at,
            "expires_at": key.expires_at,
            "last_change": changes.get(key.prefix),
        }
        for key in await ak.list_keys(agg.cache)
        if key.revoked_at is None and not key.is_expired
    ]
    resp: Response = request.app.state.templates.TemplateResponse(
        "agents.html",
        {
            "view_title": "Agents",
            "my_prefix": my_prefix,
            "me": asdict(me) if me else None,
            "peers": [asdict(p) for p in peers],
            "connected": connected,
            "now_iso": datetime.now(UTC).isoformat(),
        },
    )
    return resp


__all__ = ["router"]
