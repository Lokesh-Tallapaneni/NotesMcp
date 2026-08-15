"""Per-source credential settings — index card grid and per-source save."""

from __future__ import annotations

import logging
import os
from typing import Any

from veloce import Jinja2Templates, Request, Response, Veloce

from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.trial import trial_health_check
from notesmcp.web.routes.settings.security import require_master_session

logger = logging.getLogger(__name__)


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


def register(app: Veloce, templates: Jinja2Templates) -> None:
    """Mount /settings index and /settings/{source} POST on ``app``."""

    def _error(request: Request, msg: str, *, status_code: int = 400) -> Response:
        return templates.TemplateResponse(
            "settings/_error.html",
            {"request": request, "error": msg},
            status_code=status_code,
        )

    @require_master_session
    async def _settings_index(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService

        svc: AggregatorService = request.app.state.service
        sources = dict(svc.iter_sources())
        store = svc.credential_store
        locked = store.is_locked
        cards: list[dict[str, Any]] = []
        for name in sorted(sources):
            src = sources[name]
            schema = _schema_for(name, src)
            if schema is None:
                logger.warning("settings: no credential schema for source %r", name)
                continue
            saved: dict[str, str] = {} if locked else await store.list_for(schema.source)
            rendered = []
            for f in schema.fields:
                env_val = os.environ.get(f.env_var)
                stored_present = bool(saved.get(f.key))
                if env_val:
                    state = "env"
                elif stored_present:
                    state = "saved"
                else:
                    state = "unset"
                rendered.append({"field": f, "state": state, "stored_present": stored_present})
            cards.append({"schema": schema, "fields": rendered, "source_name": name})
        return templates.TemplateResponse(
            "settings/index.html",
            {"request": request, "cards": cards, "locked": locked},
        )

    app.get("/settings")(_settings_index)

    @require_master_session
    async def _settings_source_post(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService

        source_name = request.path_params["source"]
        svc: AggregatorService = request.app.state.service
        sources = dict(svc.iter_sources())
        store = svc.credential_store
        cache = svc.cache

        if source_name not in sources:
            return _error(request, f"Unknown source: {source_name}", status_code=404)

        if store.is_locked:
            return _error(
                request,
                "Credential store locked — set NOTESMCP_MASTER_KEY to enable saves.",
            )

        src = sources[source_name]
        schema = _schema_for(source_name, src)
        if schema is None:
            return _error(request, f"No credential schema for source {source_name!r}.")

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
            return _error(request, f"Test failed: {type(exc).__name__}: {exc}")
        if not health.healthy:
            msg = health.exc_class or "unhealthy"
            return _error(request, f"Provider health check failed: {msg}")

        for k, v in submitted.items():
            if v is not None:
                await store.set(source_name, k, v)

        await svc.rebuild_source(source_name)

        return templates.TemplateResponse(
            "settings/_saved.html",
            {"request": request, "source": source_name, "health": health},
        )

    app.post("/settings/{source}")(_settings_source_post)


__all__ = ["register"]
