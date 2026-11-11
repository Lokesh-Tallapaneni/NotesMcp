"""Sources HTML page — on-call surface for source health.

Server-render fetches every configured + unconfigured source via
list_sources. Client-side JS runs sync / health-check / configure jump
actions against the existing HTTP endpoints (/api/sync-source,
/api/sync-all, /api/source-health-check, /api/source-status).
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends, Request, Response

from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.guards import require_aggregator

router = APIRouter(tags=["sources"])


def _fmt_age(secs: int | None) -> str:
    if secs is None:
        return ""
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{secs // 60}m"
    if secs < 86400:
        return f"{secs // 3600}h"
    return f"{secs // 86400}d"


@router.get("/sources")
async def sources_page(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
) -> Response:
    """On-call source-health surface."""
    agg = require_aggregator(svc, what="sources_page")
    cards = await agg.list_sources()
    rows = [
        {
            "name": c.name,
            "identity": c.identity,
            "is_remote": c.is_remote,
            "items_total": c.items_total,
            "assigned_to_me": c.assigned_to_me,
            "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else "",
            "last_sync_age_secs": c.last_sync_age_secs,
            "last_sync_age": _fmt_age(c.last_sync_age_secs),
            "health": c.health,
            "error": c.error or "",
            "unconfigured": getattr(c, "unconfigured", False),
        }
        for c in cards
    ]
    configured = [r for r in rows if not r["unconfigured"]]
    healthy = sum(1 for r in configured if r["health"] == "ok")
    degraded = sum(1 for r in configured if r["health"] in ("stale", "warn"))
    failing = sum(1 for r in configured if r["health"] in ("error", "fail"))
    oldest = max(int(r["last_sync_age_secs"] or 0) for r in configured) if configured else 0
    resp: Response = request.app.state.templates.TemplateResponse(
        "sources.html",
        {
            "view_title": "Sources",
            "rows": rows,
            "row_count": len(rows),
            "kpis": {
                "configured": len(configured),
                "healthy": healthy,
                "degraded": degraded,
                "failing": failing,
                "unconfigured": sum(1 for r in rows if r["unconfigured"]),
                "oldest_sync": _fmt_age(oldest) if oldest else "—",
            },
        },
    )
    return resp


__all__ = ["router"]
