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

from veloce import (
    Jinja2Templates,
    JSONResponse,
    RedirectResponse,
    Request,
    Response,
    Veloce,
)

from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.trial import trial_health_check
from notesmcp.security.middleware import resolve_master_key
from notesmcp.security.session import (
    COOKIE_NAME,
    CSRF_FIELD,
    CSRF_HEADER,
    csrf_token,
    issue,
    verify,
    verify_csrf,
)

logger = logging.getLogger(__name__)


# --- login throttling (N-022) ----------------------------------------------
# Loopback callers (the normal single-user deployment) are never throttled.
# For non-loopback clients, failed passphrase attempts back off exponentially
# per client IP: after each failure the IP must wait 2^(n-1) seconds (capped)
# before another attempt is evaluated. In-process state matches the app's
# documented single-process deployment model. Successful login clears the
# counter.
_LOGIN_BACKOFF_BASE_SECS = 1.0
_LOGIN_BACKOFF_CAP_SECS = 60.0
_LOGIN_FAILURES: dict[str, tuple[int, float]] = {}
_LOGIN_FAILURES_MAX = 1024


def _login_client_ip(request: Request) -> str:
    """Resolve the true client IP honouring the reverse-proxy config.

    Behind nginx / Caddy / Traefik on the same box, request.client.host is
    always 127.0.0.1; without consulting X-Forwarded-For the throttle would
    treat every remote login attempt as loopback and silently disable the
    N-022 backoff. Reuses the same helper the API-key gate uses so the two
    surfaces can never diverge.
    """
    from notesmcp.security.middleware import _client_ip

    # Read the in-memory snapshot the middleware already populates. Env var
    # NOTESMCP_TRUST_PROXY_HEADERS is the fallback for the boot window before
    # the first middleware pass populates the store.
    trust_proxy = False
    store = getattr(request.app.state, "app_settings_store", None)
    if store is not None:
        snapshot = getattr(store, "_snapshot", None)
        if snapshot is not None:
            trust_proxy = bool(getattr(snapshot, "trust_proxy_headers", False))
    if not trust_proxy:
        trust_proxy = os.environ.get("NOTESMCP_TRUST_PROXY_HEADERS", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    return _client_ip(request, trust_proxy=trust_proxy)


def _login_is_loopback(ip: str) -> bool:
    # Empty IP is treated as remote here (fall through to throttling) —
    # a client with no peer info shouldn't get a blank check on the login
    # backoff. Loopback-only trust is limited to the literal loopback hosts.
    return ip in {"127.0.0.1", "::1", "localhost", "testclient"}


def _login_retry_after(ip: str, now: float) -> float:
    """Seconds the caller must still wait, or 0.0 when an attempt is allowed."""
    entry = _LOGIN_FAILURES.get(ip)
    if entry is None:
        return 0.0
    failures, last_at = entry
    wait = min(_LOGIN_BACKOFF_BASE_SECS * (2 ** (failures - 1)), _LOGIN_BACKOFF_CAP_SECS)
    remaining = (last_at + wait) - now
    return remaining if remaining > 0 else 0.0


def _login_record_failure(ip: str, now: float) -> None:
    failures, _ = _LOGIN_FAILURES.get(ip, (0, 0.0))
    _LOGIN_FAILURES[ip] = (failures + 1, now)
    if len(_LOGIN_FAILURES) > _LOGIN_FAILURES_MAX:
        # Bound memory: drop the oldest half by last-attempt time.
        for stale_ip, _ in sorted(_LOGIN_FAILURES.items(), key=lambda kv: kv[1][1])[
            : _LOGIN_FAILURES_MAX // 2
        ]:
            _LOGIN_FAILURES.pop(stale_ip, None)


def _login_clear(ip: str) -> None:
    _LOGIN_FAILURES.pop(ip, None)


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
    """Resolve the active master key (shared logic with the gating middleware)."""
    return resolve_master_key(request)


_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


async def _presented_csrf_token(request: Request) -> str | None:
    """Pull the CSRF token from the form body or the header."""
    header: str | None = request.headers.get(CSRF_HEADER)
    if header:
        return header
    form = await request.form()
    value = form.get(CSRF_FIELD)
    return value if isinstance(value, str) else None


def current_csrf_token(request: Request) -> str:
    """Token to embed in forms rendered for the current session (or "")."""
    return csrf_token(request.cookies.get(COOKIE_NAME), master_key=_current_master_key(request))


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
        # CSRF: every authenticated state-changing settings POST must present
        # the cookie-bound token (hidden form field or header). Defends the
        # dashboard even when it is exposed beyond localhost, where SameSite
        # alone is insufficient.
        if request.method in _STATE_CHANGING_METHODS:
            presented = await _presented_csrf_token(request)
            if not verify_csrf(presented, cookie, master_key=mk):
                return JSONResponse(
                    {"code": "csrf_failed", "message": "missing or invalid CSRF token"},
                    status_code=403,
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
        import time as _time

        form = await request.form()
        attempted = form.get("passphrase", "")
        next_path = _safe_next_path(form.get("next"))
        ip = _login_client_ip(request)
        throttled_client = not _login_is_loopback(ip)
        if throttled_client:
            remaining = _login_retry_after(ip, _time.monotonic())
            if remaining > 0:
                logger.warning("login_throttled", extra={"ip": ip, "retry_after": remaining})
                return templates.TemplateResponse(
                    "settings/login.html",
                    {
                        "request": request,
                        "next_path": next_path,
                        "error": "Too many attempts — try again shortly.",
                    },
                    status_code=429,
                    headers={"Retry-After": str(int(remaining) + 1)},
                )
        mk = _current_master_key(request)
        # Constant-time compare — even a personal deploy shouldn't leak
        # per-character timing on the passphrase field.
        if not mk or not hmac.compare_digest(
            (attempted or "").encode("utf-8"),
            (mk or "").encode("utf-8"),
        ):
            if throttled_client:
                _login_record_failure(ip, _time.monotonic())
            return templates.TemplateResponse(
                "settings/login.html",
                {"request": request, "next_path": next_path, "error": "Invalid passphrase."},
                status_code=401,
            )
        if throttled_client:
            _login_clear(ip)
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


__all__ = ["current_csrf_token", "register", "require_master_session"]
