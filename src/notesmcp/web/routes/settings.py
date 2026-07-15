"""Settings routes — login + master-key gate decorator.

Only ``/settings/login`` and ``/settings/logout`` are mounted here. The
``require_master_session`` decorator is defined for reuse by later settings
routes (index, per-source POST, /settings/security).
"""

from __future__ import annotations

import hmac
import logging
import os
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any
from urllib.parse import quote

from veloce import Jinja2Templates, RedirectResponse, Request, Response, Veloce

from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.trial import trial_health_check
from notesmcp.security.session import COOKIE_NAME, issue, verify

logger = logging.getLogger(__name__)


def _safe_next_path(raw: Any, *, default: str = "/settings") -> str:
    """Constrain a ``next`` redirect target to local paths.

    Rejects anything that could route the browser off-site after login:
    schemes, protocol-relative URLs (``//evil``), backslash splits Windows
    treats as ``/``, and CR/LF that could split the response. Returns
    ``default`` for anything that fails the check.
    """
    if not isinstance(raw, str):
        return default
    candidate = raw.strip()
    if not candidate.startswith("/"):
        return default
    if candidate.startswith("//") or candidate.startswith("/\\"):
        return default
    # CR/LF/NUL split the HTTP response; U+2028/U+2029 are JS line terminators
    # some contexts treat the same way. Reject defensively.
    if any(c in candidate for c in ("\r", "\n", "\x00", "\u2028", "\u2029")):
        return default
    return candidate


def _current_master_key(request: Request) -> str:
    """Resolve the active master key from app.state, falling back to env."""
    mk_obj = getattr(request.app.state, "master_key", None)
    if mk_obj is not None and getattr(mk_obj, "value", None):
        return str(mk_obj.value)
    return os.environ.get("NOTESMCP_MASTER_KEY", "")


def require_master_session(
    handler: Callable[..., Awaitable[Any]],
) -> Callable[..., Awaitable[Any]]:
    """Redirect to /settings/login if no valid session cookie is present."""

    @wraps(handler)
    async def wrapped(request: Request, *args: Any, **kwargs: Any) -> Any:
        mk = _current_master_key(request)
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

    def _error(request: Request, msg: str, *, status_code: int = 400) -> Response:
        return templates.TemplateResponse(
            "settings/_error.html",
            {"request": request, "error": msg},
            status_code=status_code,
        )

    @app.get("/settings/login")
    async def _login_get(request: Request) -> Any:
        next_path = _safe_next_path(request.query_params.get("next"))
        return templates.TemplateResponse(
            "settings/login.html",
            {"request": request, "next_path": next_path, "error": None},
        )

    @app.post("/settings/login")
    async def _login_post(request: Request) -> Any:
        form = await request.form()
        attempted = form.get("passphrase", "")
        next_path = _safe_next_path(form.get("next"))
        mk = _current_master_key(request)
        # Constant-time compare — even a personal deploy shouldn't leak
        # per-character timing on the passphrase field.
        if not mk or not hmac.compare_digest(
            (attempted or "").encode("utf-8"),
            (mk or "").encode("utf-8"),
        ):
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

    @require_master_session
    async def _security_get(request: Request) -> Any:
        store = getattr(request.app.state, "app_settings_store", None)
        if store is None:
            return _error(request, "Access control unavailable in this configuration.")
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
            return _error(request, "Access control unavailable in this configuration.")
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

    @require_master_session
    async def _master_key_get(request: Request) -> Any:
        mk_obj = getattr(request.app.state, "master_key", None)
        return templates.TemplateResponse(
            "settings/master_key.html",
            {
                "request": request,
                "master_key_source": getattr(mk_obj, "source", "env"),
                "master_key_path": str(getattr(mk_obj, "path", "") or ""),
                "error": None,
            },
        )

    @require_master_session
    async def _master_key_post(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.credentials.master_key import MasterKey, rotate_to

        svc: AggregatorService = request.app.state.service
        store = svc.credential_store
        if store.is_locked:
            return _error(
                request,
                "Credential store is locked — cannot rotate master key.",
                status_code=400,
            )
        form = await request.form()
        current = (form.get("current") or "").strip()
        new_key = (form.get("new_key") or "").strip()
        confirm = (form.get("confirm") or "").strip()
        existing = _current_master_key(request)
        mk_obj = getattr(request.app.state, "master_key", None)
        ctx = {
            "request": request,
            "master_key_source": getattr(mk_obj, "source", "env"),
            "master_key_path": str(getattr(mk_obj, "path", "") or ""),
            "error": None,
        }
        if not existing or current != existing:
            ctx["error"] = "Current master key did not match."
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=401)
        if not new_key or new_key != confirm:
            ctx["error"] = "New master key empty or does not match confirmation."
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=400)
        if new_key == existing:
            ctx["error"] = "New master key is identical to the current one."
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=400)
        try:
            rotated = await store.rotate_master_key(new_key=new_key)
        except Exception as exc:
            logger.exception("master_key_rotation_failed")
            ctx["error"] = f"Rotation failed: {type(exc).__name__}: {exc}"
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=500)
        path = rotate_to(new_key=new_key)
        # Replace the in-memory MasterKey so subsequent logins use the new key and
        # downgrade the source to "file" (no longer the auto-generated banner).
        request.app.state.master_key = MasterKey(value=new_key, source="file", path=path)
        logger.info(
            "master_key_rotated_via_ui",
            extra={"path": str(path), "credentials_re_encrypted": rotated},
        )
        # Invalidate every existing session: HMAC keying off the new value
        # makes the cookies fail verify(); also drop ours so we redirect to
        # /settings/login.
        resp = RedirectResponse(url="/settings/login?next=/settings/security", status_code=303)
        resp.delete_cookie(COOKIE_NAME)
        return resp

    app.get("/settings/security/master-key")(_master_key_get)
    app.post("/settings/security/master-key")(_master_key_post)

    @require_master_session
    async def _api_keys_get(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.security import api_keys as ak

        svc: AggregatorService = request.app.state.service
        keys = await ak.list_keys(svc.cache)
        return templates.TemplateResponse(
            "settings/api_keys.html",
            {"request": request, "keys": keys, "minted": None, "error": None},
        )

    @require_master_session
    async def _api_keys_post(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.security import api_keys as ak

        svc: AggregatorService = request.app.state.service
        form = await request.form()
        label = (form.get("label") or "").strip()
        if not label:
            keys = await ak.list_keys(svc.cache)
            return templates.TemplateResponse(
                "settings/api_keys.html",
                {
                    "request": request,
                    "keys": keys,
                    "minted": None,
                    "error": "Label is required.",
                },
                status_code=400,
            )
        try:
            minted = await ak.mint(svc.cache, label=label)
        except ValueError as exc:
            keys = await ak.list_keys(svc.cache)
            return templates.TemplateResponse(
                "settings/api_keys.html",
                {"request": request, "keys": keys, "minted": None, "error": str(exc)},
                status_code=400,
            )
        keys = await ak.list_keys(svc.cache)
        return templates.TemplateResponse(
            "settings/api_keys.html",
            {"request": request, "keys": keys, "minted": minted, "error": None},
        )

    @require_master_session
    async def _api_keys_revoke_post(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.security import api_keys as ak

        svc: AggregatorService = request.app.state.service
        prefix = request.path_params["prefix"]
        await ak.revoke(svc.cache, prefix=prefix)
        return RedirectResponse(url="/settings/security/api-keys", status_code=303)

    app.get("/settings/security/api-keys")(_api_keys_get)
    app.post("/settings/security/api-keys")(_api_keys_post)
    app.post("/settings/security/api-keys/{prefix}/revoke")(_api_keys_revoke_post)


__all__ = ["register", "require_master_session"]
