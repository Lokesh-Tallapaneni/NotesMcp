"""Dashboard view and its manual sync trigger."""

from __future__ import annotations

from veloce import JSONResponse, Request, Response, Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.guards import WriteService
from notesmcp.web.routes.events import _spawn_bg


def register(app: Veloce) -> None:
    """Mount the dashboard page and its sync-trigger endpoint on ``app``."""
    svc: WriteService = app.state.service
    templates = app.state.templates

    @app.get("/dashboard")
    async def _dashboard(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        ds: DashboardService = app.state.dashboard
        view = await ds.build_view(source_filter=source)
        mk_obj = getattr(app.state, "master_key", None)
        return templates.TemplateResponse(
            "dashboard.html",
            {
                "view_title": "Dashboard",
                "view": view,
                "active_source": source,
                "master_key_source": getattr(mk_obj, "source", None),
                "master_key_path": str(getattr(mk_obj, "path", "") or ""),
            },
        )

    @app.post("/api/dashboard/sync")
    async def _dashboard_sync() -> Response:
        # ItemService keeps the not_remote 400 + lock semantics; AggregatorService
        # fans out via sync_all(). Wire format diverges per branch by design.
        if isinstance(svc, AggregatorService):
            _spawn_bg(app, svc.sync_all())
            return Response(status_code=202)
        ds: DashboardService = app.state.dashboard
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


__all__ = ["register"]
