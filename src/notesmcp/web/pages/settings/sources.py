"""Per-source credential settings — index card grid and per-source save."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from veloce import APIRouter, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services import sources as source_service
from notesmcp.web import state as app_state
from notesmcp.web.deps import get_aggregator
from notesmcp.web.pages.settings.security import settings_error

logger = logging.getLogger(__name__)

router = APIRouter(tags=["settings", "sources"])


@router.get("/settings")
async def settings_index(request: Request) -> Any:
    """Settings shell; every section loads from ``/api/v1/settings/*``."""
    from notesmcp.web.pages._render import render_page as _page

    return _page(request, "settingspage.html", "Settings", "settings")


@router.get("/settings/connect")
async def settings_connect(request: Request) -> Any:
    """Connect-a-source wizard shell; it uses ``/api/v1/settings/sources``."""
    from notesmcp.web.pages._render import render_page as _page

    return _page(request, "miscpage.html", "Connect a source", "sources")


@router.post("/settings/{source}")
async def settings_source_post(
    request: Request,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> Any:
    source_name = request.path_params["source"]
    templates = app_state.templates(request)
    sources = dict(svc.iter_sources())
    store = svc.credential_store

    if source_name not in sources:
        return settings_error(request, f"Unknown source: {source_name}", status_code=404)

    if store.is_locked:
        return settings_error(
            request,
            "Your source credentials are locked: set NOTESMCP_MASTER_KEY to enable saves.",
        )

    schema = source_service.credential_schema_for(source_name, sources[source_name])
    if schema is None:
        return settings_error(request, f"No credential schema for source {source_name!r}.")

    form = await request.form()
    submitted: dict[str, str | None] = {
        f.key: (form.get(f.key) or "").strip() or None for f in schema.fields
    }
    try:
        saved = await source_service.save_credentials(svc, schema, submitted)
    except ValidationError as exc:
        return settings_error(request, exc.reason)

    return templates.TemplateResponse(
        "settings/_saved.html",
        {"request": request, "source": source_name, "health": saved.health},
    )


__all__ = ["router"]
