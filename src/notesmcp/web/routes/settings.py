"""Settings routes — login + master-key gate decorator.

Only ``/settings/login`` and ``/settings/logout`` are mounted here. The
``require_master_session`` decorator is defined for reuse by later settings
routes (index, per-source POST, /settings/security).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any
from urllib.parse import quote

from veloce import Jinja2Templates, RedirectResponse, Request, Veloce

from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.trial import trial_health_check
from notesmcp.security.session import COOKIE_NAME, issue, verify

logger = logging.getLogger(__name__)


def require_master_session(
    handler: Callable[..., Awaitable[Any]],
) -> Callable[..., Awaitable[Any]]:
    """Redirect to /settings/login if no valid session cookie is present."""

    @wraps(handler)
    async def wrapped(request: Request, *args: Any, **kwargs: Any) -> Any:
        mk = os.environ.get("NOTESMCP_MASTER_KEY", "")
        cookie = request.cookies.get(COOKIE_NAME)
        if not verify(cookie, master_key=mk):
            return RedirectResponse(
                url=f"/settings/login?next={quote(str(request.url.path))}",
                status_code=303,
            )
        return await handler(request, *args, **kwargs)

    return wrapped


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
    """Mount login/logout routes on ``app``."""

    @app.get("/settings/login")
    async def _login_get(request: Request) -> Any:
        next_path = request.query_params.get("next", "/settings")
        return templates.TemplateResponse(
            "settings/login.html",
            {"request": request, "next_path": next_path, "error": None},
        )

    @app.post("/settings/login")
    async def _login_post(request: Request) -> Any:
        form = await request.form()
        attempted = form.get("passphrase", "")
        next_path = form.get("next", "/settings")
        mk = os.environ.get("NOTESMCP_MASTER_KEY", "")
        if not mk or attempted != mk:
            return templates.TemplateResponse(
                "settings/login.html",
                {"request": request, "next_path": next_path, "error": "Invalid passphrase."},
                status_code=401,
            )
        resp = RedirectResponse(url=next_path, status_code=303)
        resp.set_cookie(
            COOKIE_NAME,
            issue(master_key=mk),
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            max_age=24 * 3600,
        )
        return resp

    @app.post("/settings/logout")
    async def _logout_post(request: Request) -> Any:
        resp = RedirectResponse(url="/dashboard", status_code=303)
        resp.delete_cookie(COOKIE_NAME)
        return resp

    @require_master_session
    async def _settings_index(request: Request) -> Any:
        svc = request.app.state.service
        sources = getattr(svc, "_sources", None)
        store = getattr(svc, "_credential_store", None)
        if sources is None or store is None:
            return templates.TemplateResponse(
                "settings/index.html",
                {"request": request, "cards": [], "locked": True},
            )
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
        source_name = request.path_params["source"]
        svc = request.app.state.service

        sources = getattr(svc, "_sources", None)
        store = getattr(svc, "_credential_store", None)
        cache = getattr(svc, "_cache", None)
        if sources is None or store is None or cache is None:
            return templates.TemplateResponse(
                "settings/_error.html",
                {
                    "request": request,
                    "error": "Credential settings unavailable in this configuration.",
                },
                status_code=400,
            )

        if source_name not in sources:
            return templates.TemplateResponse(
                "settings/_error.html",
                {"request": request, "error": f"Unknown source: {source_name}"},
                status_code=404,
            )

        if store.is_locked:
            return templates.TemplateResponse(
                "settings/_error.html",
                {
                    "request": request,
                    "error": ("Credential store locked — set NOTESMCP_MASTER_KEY to enable saves."),
                },
                status_code=400,
            )

        src = sources[source_name]
        schema = _schema_for(source_name, src)
        if schema is None:
            return templates.TemplateResponse(
                "settings/_error.html",
                {
                    "request": request,
                    "error": f"No credential schema for source {source_name!r}.",
                },
                status_code=400,
            )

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
            return templates.TemplateResponse(
                "settings/_error.html",
                {
                    "request": request,
                    "error": f"Test failed: {type(exc).__name__}: {exc}",
                },
                status_code=400,
            )
        if not health.healthy:
            msg = health.exc_class or "unhealthy"
            return templates.TemplateResponse(
                "settings/_error.html",
                {"request": request, "error": f"Provider health check failed: {msg}"},
                status_code=400,
            )

        for k, v in submitted.items():
            if v is not None:
                await store.set(source_name, k, v)

        await svc.rebuild_source(source_name)

        return templates.TemplateResponse(
            "settings/_saved.html",
            {"request": request, "source": source_name, "health": health},
        )

    app.post("/settings/{source}")(_settings_source_post)

    @require_master_session
    async def _security_get(request: Request) -> Any:
        store = getattr(request.app.state, "app_settings_store", None)
        if store is None:
            return templates.TemplateResponse(
                "settings/_error.html",
                {"request": request, "error": "Access control unavailable in this configuration."},
                status_code=400,
            )
        cfg = await store.snapshot()
        return templates.TemplateResponse(
            "settings/security.html",
            {"request": request, "cfg": cfg},
        )

    @require_master_session
    async def _security_post(request: Request) -> Any:
        from notesmcp.security.settings_store import AppSettings

        store = getattr(request.app.state, "app_settings_store", None)
        if store is None:
            return templates.TemplateResponse(
                "settings/_error.html",
                {"request": request, "error": "Access control unavailable in this configuration."},
                status_code=400,
            )
        form = await request.form()
        origins = tuple(
            line.strip()
            for line in (form.get("allowed_origins") or "").splitlines()
            if line.strip()
        )
        ips = tuple(
            line.strip() for line in (form.get("allowed_ips") or "").splitlines() if line.strip()
        )
        cfg = AppSettings(
            allowed_origins=origins,
            allowed_ips=ips,
            require_master_key_for_dashboard=form.get("require_master_key_for_dashboard") == "on",
            trust_proxy_headers=form.get("trust_proxy_headers") == "on",
        )
        await store.save(cfg)
        return RedirectResponse(url="/settings/security", status_code=303)

    app.get("/settings/security")(_security_get)
    app.post("/settings/security")(_security_post)


__all__ = ["register", "require_master_session"]
