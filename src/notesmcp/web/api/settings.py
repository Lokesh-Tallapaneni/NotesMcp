"""JSON API behind the Settings page: preferences, access, sign-in and the database.

Keys (``api_keys``), outbound webhooks and source credentials live at their own domain's path;
``SettingsAuthMiddleware`` gates them and ``/api/v1/settings/*`` alike (session or admin key, and a
CSRF token for a browser's writes).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Annotated, Any
from urllib.parse import urlsplit

from veloce import APIRouter, Body, Request

from notesmcp.core.errors import ConfigError, PreconditionFailedError
from notesmcp.security.middleware import resolve_master_key
from notesmcp.security.settings_store import AppSettings
from notesmcp.services import appearance as appearance_service
from notesmcp.services import connect_phone, two_step
from notesmcp.services import items as item_service
from notesmcp.services import sources as source_service
from notesmcp.services.settings import (
    build_security_settings,
    check_new_password,
    database_line,
    rotate_master_key,
)
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import if_match, send_etag
from notesmcp.web.deps import Agg, Flag, needs_person, needs_scope, read_flag
from notesmcp.web.schemas import (
    AppearanceResponse,
    DatabaseInfoResponse,
    MasterKeyInfoResponse,
    McpSettingsResponse,
    MyNameResponse,
    PasswordStateResponse,
    PhoneTabsResponse,
    ReloginResponse,
    SecuritySettingsResponse,
    SettingsSourceCardResponse,
    SettingsSourcesResponse,
    TwoStepCodesResponse,
    TwoStepSetupResponse,
    TwoStepStateResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])


# --- sources ----------------------------------------------------------------------------------


@router.get("/sources")
async def settings_sources(svc: Agg) -> SettingsSourcesResponse:
    """One card per enabled source: its credential fields and whether each is set."""
    store = svc.credential_store
    locked = store.is_locked
    cards: list[dict[str, Any]] = []
    for name, src in sorted(dict(svc.iter_sources()).items()):
        schema = source_service.credential_schema_for(name, src)
        if schema is None:
            continue
        saved: dict[str, str] = {} if locked else await store.readable_for(schema.source)
        fields = []
        for f in schema.fields:
            configured = svc.settings.configured_credential(f.env_var)
            state = "env" if configured else "saved" if saved.get(f.key) else "unset"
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
        cards.append(
            {
                "name": name,
                "title": schema.title,
                "kind": source_service.source_kind(name).value,
                "fields": fields,
            }
        )
    return SettingsSourcesResponse(
        locked=locked,
        items=[SettingsSourceCardResponse.model_validate(c) for c in cards],
        next_cursor=None,
        limit=len(cards),
        total=len(cards),
    )


# --- MCP server -------------------------------------------------------------------------------


@router.get("/mcp")
async def settings_mcp(request: Request, svc: Agg) -> McpSettingsResponse:
    """The published tool profile and ready-to-paste client configs (read-only: set at startup)."""
    from notesmcp.mcp_surface import CORE_TOOLS

    base = str(request.base_url).rstrip("/")
    return McpSettingsResponse(
        toolset=svc.settings.mcp_toolset,
        core_tools=len(CORE_TOOLS),
        http_config={
            "mcpServers": {
                "notesmcp": {
                    "type": "http",
                    "url": f"{base}/mcp",
                    "headers": {"Authorization": "Bearer <your key>"},
                }
            }
        },
        stdio_config={"mcpServers": {"notesmcp": {"command": "uv", "args": ["run", "notesmcp"]}}},
    )


# --- access control ---------------------------------------------------------------------------


def _security_payload(cfg: AppSettings) -> SecuritySettingsResponse:
    return SecuritySettingsResponse(
        allowed_origins=list(cfg.allowed_origins),
        allowed_ips=list(cfg.allowed_ips),
        require_master_key_for_dashboard=cfg.require_master_key_for_dashboard,
        trust_proxy_headers=cfg.trust_proxy_headers,
    )


def _store(request: Request) -> Any:
    store = app_state.settings_store(request)
    if store is None:
        raise ConfigError("Access control is unavailable in this configuration.")
    return store


def _security_tagged(payload: SecuritySettingsResponse) -> SecuritySettingsResponse:
    """Send the config's version; the settings carry no updated_at, so it is a content hash."""
    send_etag(_security_version(payload))
    return payload


def _security_version(payload: SecuritySettingsResponse) -> str:
    return hashlib.sha256(payload.model_dump_json().encode()).hexdigest()[:16]


@router.get("/security")
async def settings_security_get(request: Request) -> SecuritySettingsResponse:
    return _security_tagged(_security_payload(await _store(request).snapshot()))


@router.put("/security", dependencies=[needs_person("change who may connect")])
async def settings_security_put(
    request: Request,
    allowed_origins: Annotated[list[str], Body(embed=True)],
    allowed_ips: Annotated[list[str], Body(embed=True)],
    require_master_key_for_dashboard: Annotated[Flag, Body(embed=True)],
    trust_proxy_headers: Annotated[Flag, Body(embed=True)],
) -> SecuritySettingsResponse:
    from notesmcp.security.middleware import client_ip, request_origin

    expected = if_match(request)
    if expected is not None:
        current = _security_payload(await _store(request).snapshot())
        if _security_version(current) != expected:
            raise PreconditionFailedError(
                resource_id="security", current_updated_at=None, kind="settings"
            )
    trust_proxy = read_flag(trust_proxy_headers, "trust_proxy_headers")
    cfg = build_security_settings(
        allowed_origins=allowed_origins,
        allowed_ips=allowed_ips,
        require_master_key_for_dashboard=read_flag(
            require_master_key_for_dashboard, "require_master_key_for_dashboard"
        ),
        trust_proxy_headers=trust_proxy,
        client_ip=client_ip(request, trust_proxy=trust_proxy),
        client_origin=request_origin(request),
    )
    await _store(request).save(cfg)
    return _security_tagged(_security_payload(cfg))


# --- my name: what "assigned to me" matches on local items -------------------------------------


@router.get("/me")
async def settings_me_get(svc: Agg) -> MyNameResponse:
    return MyNameResponse(**await item_service.my_name(svc))


@router.put("/me", dependencies=[needs_scope("write")])
async def settings_me_put(svc: Agg, name: Annotated[str, Body(embed=True)]) -> MyNameResponse:
    return MyNameResponse(**await item_service.set_my_name(svc, name))


# --- appearance: the palette every page is drawn in, for every browser and device ------------


@router.get("/appearance")
async def settings_appearance_get(svc: Agg) -> AppearanceResponse:
    return AppearanceResponse(**await appearance_service.get_palette(svc))


@router.put("/appearance", dependencies=[needs_scope("write")])
async def settings_appearance_put(
    request: Request, svc: Agg, palette: Annotated[str, Body(embed=True)]
) -> AppearanceResponse:
    out = await appearance_service.set_palette(svc, palette)
    app_state.set_palette(request.app, out["palette"])
    return AppearanceResponse(**out)


@router.get("/phone-tabs")
async def settings_phone_tabs_get(svc: Agg) -> PhoneTabsResponse:
    return PhoneTabsResponse(**await appearance_service.get_phone_tabs(svc))


@router.put("/phone-tabs", dependencies=[needs_scope("write")])
async def settings_phone_tabs_put(
    request: Request, svc: Agg, tabs: Annotated[list[str], Body(embed=True)]
) -> PhoneTabsResponse:
    out = await appearance_service.set_phone_tabs(svc, tabs)
    app_state.set_phone_tabs(request.app, out["tabs"])
    return PhoneTabsResponse(**out)


# --- sessions ---------------------------------------------------------------------------------


@router.delete("/sessions", status_code=204, dependencies=[needs_person("sign out the browsers")])
async def settings_sessions_revoke(request: Request, svc: Agg) -> None:
    """Sign out every browser signed in to Settings, this one included, and every phone that
    signed in with the password."""
    from notesmcp.security.middleware import revoke_sessions

    await revoke_sessions(request)
    await connect_phone.revoke_signed_in_phones(svc)


# --- sign-in password ---------------------------------------------------------------------------


@router.get("/sign-in-password")
async def settings_password_state(request: Request) -> PasswordStateResponse:
    """Whether a sign-in password is set (the master key signs in until one is)."""
    store = app_state.settings_store(request)
    return PasswordStateResponse(set=store is not None and await store.password_hash() is not None)


@router.put("/sign-in-password", dependencies=[needs_person("set the sign-in password")])
async def settings_password_set(
    request: Request,
    svc: Agg,
    current: Annotated[str, Body("", embed=True)],
    new_password: Annotated[str, Body(embed=True)],
    confirm: Annotated[str, Body(embed=True)],
) -> ReloginResponse:
    """Set or change the sign-in password. Every browser, and every phone that signed in with
    the password, is signed out afterwards."""
    store = app_state.settings_store(request)
    if store is None:
        raise ConfigError("Access settings are unavailable in this configuration.")
    # scrypt takes about half a second by design, so it runs off the event loop.
    encoded = await asyncio.to_thread(
        check_new_password,
        existing_hash=await store.password_hash(),
        current=current,
        new_password=new_password,
        confirm=confirm,
        master_key=resolve_master_key(request),
    )
    await store.set_password_hash(encoded)
    await connect_phone.revoke_signed_in_phones(svc)
    return ReloginResponse(ok=True, relogin=True)


@router.get("/sign-in-codes")
async def settings_two_step_state(request: Request, svc: Agg) -> TwoStepStateResponse:
    """Whether sign-in asks for a code from an authenticator app, and the recovery codes left."""
    state = await two_step.get_two_step(svc, resolve_master_key(request))
    return TwoStepStateResponse(on=state.on, recovery_left=state.recovery_left)


@router.post("/sign-in-codes", dependencies=[needs_person("set up sign-in codes")])
async def settings_two_step_setup(request: Request, svc: Agg) -> TwoStepSetupResponse:
    """A new authenticator secret to scan; sign-in codes start once a code from it is confirmed."""
    account = urlsplit(str(request.base_url)).hostname or "NotesMCP"
    setup = await two_step.begin_two_step(svc, resolve_master_key(request), account)
    return TwoStepSetupResponse(
        secret=setup.secret,
        uri=setup.uri,
        qr_svg=connect_phone.qr_svg(setup.uri, title="QR code for your authenticator app"),
    )


@router.put("/sign-in-codes", dependencies=[needs_person("turn on sign-in codes")])
async def settings_two_step_confirm(
    request: Request, svc: Agg, code: Annotated[str, Body(embed=True)]
) -> TwoStepCodesResponse:
    """Turn sign-in codes on with a code from the app; answers the recovery codes, shown once."""
    codes = await two_step.confirm_two_step(svc, resolve_master_key(request), code)
    return TwoStepCodesResponse(recovery_codes=codes)


@router.delete("/sign-in-codes", dependencies=[needs_person("turn off sign-in codes")])
async def settings_two_step_off(
    request: Request, svc: Agg, code: Annotated[str, Body(embed=True)]
) -> TwoStepStateResponse:
    """Turn sign-in codes off; a current code (or a recovery code) proves you still have them."""
    await two_step.turn_off_two_step(svc, resolve_master_key(request), code)
    return TwoStepStateResponse(on=False, recovery_left=0)


# --- database ---------------------------------------------------------------------------------


@router.get("/database")
async def settings_database(svc: Agg) -> DatabaseInfoResponse:
    """Which database holds the data (read-only: NOTESMCP_DATABASE_URL, set at startup)."""
    return DatabaseInfoResponse(database=database_line(svc.settings))


# --- master key -------------------------------------------------------------------------------


@router.get("/master-key")
async def settings_master_key_get(request: Request) -> MasterKeyInfoResponse:
    mk = app_state.master_key(request)
    return MasterKeyInfoResponse(
        source=str(getattr(mk, "source", "env")), path=str(getattr(mk, "path", "") or "")
    )


@router.post("/master-key", dependencies=[needs_person("change the master key")])
async def settings_master_key_rotate(
    request: Request,
    svc: Agg,
    current: Annotated[str, Body(embed=True)],
    new_key: Annotated[str, Body(embed=True)],
    confirm: Annotated[str, Body(embed=True)],
) -> ReloginResponse:
    store = svc.credential_store
    if store.is_locked:
        raise ConfigError("Your source credentials are locked: cannot rotate the master key.")
    master_key = await rotate_master_key(
        store,
        existing=resolve_master_key(request),
        current=current,
        new_key=new_key,
        confirm=confirm,
        source=str(getattr(app_state.master_key(request), "source", "file")),
    )
    app_state.set_master_key(request, master_key)
    return ReloginResponse(ok=True, relogin=True)


__all__ = ["router"]
