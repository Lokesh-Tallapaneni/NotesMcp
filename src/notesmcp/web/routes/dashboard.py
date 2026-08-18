"""Dashboard view and its manual sync trigger."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Depends, JSONResponse, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.routes.events import _spawn_bg
from notesmcp.web.schemas import ErrorResponse

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard")
async def dashboard(request: Request, source: str | None = None) -> Response:
    ds: DashboardService = request.app.state.dashboard
    view = await ds.build_view(source_filter=source)
    mk_obj = getattr(request.app.state, "master_key", None)
    resp: Response = request.app.state.templates.TemplateResponse(
        "dashboard.html",
        {
            "view_title": "Dashboard",
            "view": view,
            "active_source": source,
            "master_key_source": getattr(mk_obj, "source", None),
            "master_key_path": str(getattr(mk_obj, "path", "") or ""),
        },
    )
    return resp


@router.post(
    "/api/dashboard/sync",
    responses={
        400: {"model": ErrorResponse, "description": "backend is not remote"},
    },
)
async def dashboard_sync(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
) -> Response:
    # ItemService keeps the not_remote 400 + lock semantics; AggregatorService
    # fans out via sync_all(). Wire format diverges per branch by design.
    if isinstance(svc, AggregatorService):
        _spawn_bg(request.app, svc.sync_all())
        return Response(status_code=202)
    ds: DashboardService = request.app.state.dashboard
    info = await svc.backend_info()
    if not info["is_remote"]:
        return JSONResponse(
            {
                "code": "not_remote",
                "message": f"backend {info['backend']} has no remote to sync",
            },
            status_code=400,
        )
    scheduled = ds.schedule_sync()
    return Response(status_code=202 if scheduled else 200)


__all__ = ["router"]
