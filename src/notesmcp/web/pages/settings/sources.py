"""Per-source credential settings — index card grid and per-source save."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from veloce import APIRouter, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.trial import trial_health_check
from notesmcp.web import state as app_state
from notesmcp.web.deps import get_aggregator
from notesmcp.web.pages.settings.security import settings_error

logger = logging.getLogger(__name__)

router = APIRouter(tags=["settings", "sources"])


def _schema_for(name: str, src: Any) -> CredentialSchema | None:
    """Resolve the CredentialSchema for any registered source.

    Sources except blob expose a class-level CREDENTIAL_SCHEMA. Blob has three
    module-level schemas, one per backend. UnconfiguredSource carries the schema
    on the instance.
    """
    instance_schema = getattr(src, "CREDENTIAL_SCHEMA", None)
    if isinstance(instance_schema, CredentialSchema):
        return instance_schema
    from notesmcp.sources.blob import (
        DROPBOX_CREDENTIAL_SCHEMA,
        GDRIVE_CREDENTIAL_SCHEMA,
        S3_CREDENTIAL_SCHEMA,
    )

    return {
        "dropbox": DROPBOX_CREDENTIAL_SCHEMA,
        "s3": S3_CREDENTIAL_SCHEMA,
        "gdrive": GDRIVE_CREDENTIAL_SCHEMA,
    }.get(name)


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
    cache = svc.cache

    if source_name not in sources:
        return settings_error(request, f"Unknown source: {source_name}", status_code=404)

    if store.is_locked:
        return settings_error(
            request,
            "Credential store locked — set NOTESMCP_MASTER_KEY to enable saves.",
        )

    src = sources[source_name]
    schema = _schema_for(source_name, src)
    if schema is None:
        return settings_error(request, f"No credential schema for source {source_name!r}.")

    form = await request.form()
    submitted: dict[str, str | None] = {
        f.key: (form.get(f.key) or "").strip() or None for f in schema.fields
    }

    # Empty submitted field falls back to stored value so operators can update one at a time.
    stored = await store.list_for(source_name)
    merged: dict[str, str | None] = {}
    for f in schema.fields:
        v = submitted.get(f.key)
        merged[f.key] = v if v else stored.get(f.key)

    try:
        health = await trial_health_check(source_name, merged, cache=cache)
    except Exception as exc:
        logger.warning(
            "settings_trial_failed",
            extra={"source": source_name, "exc_class": type(exc).__name__},
        )
        return settings_error(request, f"Test failed: {type(exc).__name__}: {exc}")
    if not health.healthy:
        msg = health.exc_class or "unhealthy"
        return settings_error(request, f"Provider health check failed: {msg}")

    for k, v in submitted.items():
        if v is not None:
            await store.set(source_name, k, v)

    await svc.rebuild_source(source_name)

    return templates.TemplateResponse(
        "settings/_saved.html",
        {"request": request, "source": source_name, "health": health},
    )


__all__ = ["router", "trial_health_check"]
