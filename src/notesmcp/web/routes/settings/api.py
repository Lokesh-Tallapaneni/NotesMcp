"""JSON API behind the v3 Settings page.

Same session + CSRF gate as the old ``/settings/*`` routes (``SettingsAuthMiddleware`` also covers
``/api/settings/*``), same underlying stores and checks; only the transport is JSON.
"""

from __future__ import annotations

import hmac
import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from veloce import APIRouter, Body, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ConfigError, ValidationError
from notesmcp.credentials.trial import trial_health_check
from notesmcp.security import api_keys as ak
from notesmcp.security.settings_store import AppSettings
from notesmcp.web import state as app_state
from notesmcp.web.deps import get_aggregator
from notesmcp.web.routes.settings.security import _current_master_key
from notesmcp.web.routes.settings.sources import _schema_for

logger = logging.getLogger(__name__)

router = APIRouter(tags=["settings"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


# --- sources ----------------------------------------------------------------------------------


@router.get("/api/settings/sources")
async def settings_sources(svc: _Agg) -> dict[str, Any]:
    """One card per enabled source: its credential fields and whether each is set."""
    store = svc.credential_store
    locked = store.is_locked
    cards: list[dict[str, Any]] = []
    for name, src in sorted(dict(svc.iter_sources()).items()):
        schema = _schema_for(name, src)
        if schema is None:
            continue
        saved: dict[str, str] = {} if locked else await store.list_for(schema.source)
        fields = []
        for f in schema.fields:
            state = "env" if os.environ.get(f.env_var) else "saved" if saved.get(f.key) else "unset"
            fields.append(
                {
                    "key": f.key,
                    "label": f.label,
                    "kind": f.kind,
                    "required": f.required,
                    "help": f.help_text,
                    "env_var": f.env_var,
                    "state": state,
                }
            )
        cards.append({"name": name, "title": schema.title, "fields": fields})
    return {"locked": locked, "sources": cards}


@router.post("/api/settings/sources/{name}")
async def settings_save_source(
    svc: _Agg,
    name: str,
    values: Annotated[dict[str, str], Body(embed=True)],
) -> dict[str, Any]:
    """Test the credentials against the provider, store them, and rebuild the source."""
    sources = dict(svc.iter_sources())
    store = svc.credential_store
    if name not in sources:
        raise ValidationError(field="name", reason=f"unknown source: {name}")
    if store.is_locked:
        raise ConfigError("Credential store locked: set NOTESMCP_MASTER_KEY to enable saves.")
    schema = _schema_for(name, sources[name])
    if schema is None:
        raise ValidationError(field="name", reason=f"no credential schema for {name}")
    submitted = {f.key: (values.get(f.key) or "").strip() or None for f in schema.fields}
    stored = await store.list_for(name)
    merged = {f.key: submitted[f.key] or stored.get(f.key) for f in schema.fields}
    try:
        health = await trial_health_check(name, merged, cache=svc.cache)
    except Exception as exc:
        logger.warning("settings_trial_failed", extra={"source": name})
        raise ValidationError(field="credentials", reason=f"{type(exc).__name__}: {exc}") from exc
    if not health.healthy:
        raise ValidationError(
            field="credentials", reason=f"provider health check failed: {health.exc_class}"
        )
    for key, value in submitted.items():
        if value is not None:
            await store.set(name, key, value)
    await svc.rebuild_source(name)
    return {"ok": True, "latency_ms": health.latency_ms}


# --- MCP server -------------------------------------------------------------------------------


@router.get("/api/settings/mcp")
async def settings_mcp(request: Request, svc: _Agg) -> dict[str, Any]:
    """The published tool profile and ready-to-paste client configs (read-only: set at startup)."""
    from notesmcp.mcp_surface import CORE_TOOLS

    base = str(request.base_url).rstrip("/")
    return {
        "toolset": svc.settings.mcp_toolset,
        "core_tools": len(CORE_TOOLS),
        "http_config": {
            "mcpServers": {
                "notesmcp": {
                    "type": "http",
                    "url": f"{base}/mcp",
                    "headers": {"Authorization": "Bearer <your key>"},
                }
            }
        },
        "stdio_config": {
            "mcpServers": {"notesmcp": {"command": "uv", "args": ["run", "notesmcp"]}}
        },
    }


# --- access control ---------------------------------------------------------------------------


def _security_payload(cfg: AppSettings) -> dict[str, Any]:
    return {
        "allowed_origins": list(cfg.allowed_origins),
        "allowed_ips": list(cfg.allowed_ips),
        "require_master_key_for_dashboard": cfg.require_master_key_for_dashboard,
        "trust_proxy_headers": cfg.trust_proxy_headers,
    }


def _store(request: Request) -> Any:
    store = app_state.settings_store(request)
    if store is None:
        raise ConfigError("Access control is unavailable in this configuration.")
    return store


@router.get("/api/settings/security")
async def settings_security_get(request: Request) -> dict[str, Any]:
    return _security_payload(await _store(request).snapshot())


@router.put("/api/settings/security")
async def settings_security_put(
    request: Request,
    allowed_origins: Annotated[list[str], Body(embed=True)],
    allowed_ips: Annotated[list[str], Body(embed=True)],
    require_master_key_for_dashboard: Annotated[bool, Body(embed=True)],
    trust_proxy_headers: Annotated[bool, Body(embed=True)],
) -> dict[str, Any]:
    import ipaddress

    ips = tuple(i.strip() for i in allowed_ips if i.strip())
    for entry in ips:
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            raise ValidationError(
                field="allowed_ips", reason=f"not an IP or CIDR: {entry}"
            ) from exc
    from notesmcp.security.middleware import _client_ip, _ip_allowed

    me = _client_ip(request, trust_proxy=trust_proxy_headers)
    if ips and not _ip_allowed(me, ips):
        raise ValidationError(
            field="allowed_ips", reason=f"this list would lock you out (you are {me or 'unknown'})"
        )
    cfg = AppSettings(
        allowed_origins=tuple(o.strip() for o in allowed_origins if o.strip()),
        allowed_ips=ips,
        require_master_key_for_dashboard=require_master_key_for_dashboard,
        trust_proxy_headers=trust_proxy_headers,
    )
    await _store(request).save(cfg)
    return _security_payload(cfg)


# --- API keys ---------------------------------------------------------------------------------


@router.get("/api/settings/api-keys")
async def settings_keys_list(svc: _Agg) -> dict[str, Any]:
    return {
        "keys": [
            {
                "prefix": k.prefix,
                "label": k.label,
                "scope": k.scope,
                "created_at": k.created_at,
                "last_used_at": k.last_used_at,
                "expires_at": k.expires_at,
                "revoked_at": k.revoked_at,
                "expired": k.is_expired,
            }
            for k in await ak.list_keys(svc.cache)
        ]
    }


@router.post("/api/settings/api-keys")
async def settings_keys_mint(
    svc: _Agg,
    label: Annotated[str, Body(embed=True)],
    scope: Annotated[str, Body(embed=True)] = "write",
    expires_days: Annotated[int | None, Body(None, embed=True)] = None,
) -> dict[str, Any]:
    """Mint a key; the token is returned once and never stored in clear."""
    if not label.strip():
        raise ValidationError(field="label", reason="label is required")
    if expires_days is not None and expires_days < 1:
        raise ValidationError(field="expires_days", reason="must be at least 1")
    expires_at = datetime.now(UTC) + timedelta(days=expires_days) if expires_days else None
    try:
        minted = await ak.mint(svc.cache, label=label, scope=scope, expires_at=expires_at)
    except ValueError as exc:
        raise ValidationError(field="scope", reason=str(exc)) from exc
    return {"prefix": minted.prefix, "label": minted.label, "token": minted.token}


@router.post("/api/settings/api-keys/{prefix}/revoke")
async def settings_keys_revoke(svc: _Agg, prefix: str) -> dict[str, Any]:
    if not await ak.revoke(svc.cache, prefix=prefix):
        from notesmcp.core.errors import NotFoundError

        raise NotFoundError(f"no key with prefix {prefix!r}")
    return {"ok": True}


# --- master key -------------------------------------------------------------------------------


@router.get("/api/settings/master-key")
async def settings_master_key_get(request: Request) -> dict[str, Any]:
    mk = app_state.master_key(request)
    return {
        "source": getattr(mk, "source", "env"),
        "path": str(getattr(mk, "path", "") or ""),
    }


@router.post("/api/settings/master-key")
async def settings_master_key_rotate(
    request: Request,
    svc: _Agg,
    current: Annotated[str, Body(embed=True)],
    new_key: Annotated[str, Body(embed=True)],
    confirm: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    from notesmcp.credentials.master_key import MasterKey, rotate_to

    store = svc.credential_store
    if store.is_locked:
        raise ConfigError("Credential store is locked: cannot rotate the master key.")
    existing = _current_master_key(request)
    if not existing or not hmac.compare_digest(current.strip().encode(), existing.encode()):
        raise ValidationError(field="current", reason="current master key did not match")
    new_key, confirm = new_key.strip(), confirm.strip()
    if not new_key or new_key != confirm:
        raise ValidationError(field="new_key", reason="empty or does not match the confirmation")
    if new_key == existing:
        raise ValidationError(field="new_key", reason="identical to the current key")
    await store.rotate_master_key(new_key=new_key)
    path = rotate_to(new_key=new_key)
    app_state.set_master_key(request, MasterKey(value=new_key, source="file", path=path))
    return {"ok": True, "relogin": True}


__all__ = ["router"]
