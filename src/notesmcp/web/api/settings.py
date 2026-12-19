"""JSON API behind the v3 Settings page.

Same session + CSRF gate as the old ``/settings/*`` routes (``SettingsAuthMiddleware`` also covers
``/api/v1/settings/*``), same underlying stores and checks; only the transport is JSON.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from veloce import APIRouter, Body, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ConfigError, PreconditionFailedError, ValidationError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.security.actions import GROUP_LABELS, all_action_names
from notesmcp.security.middleware import resolve_master_key
from notesmcp.security.settings_store import AppSettings
from notesmcp.services import api_keys as key_service
from notesmcp.services import appearance as appearance_service
from notesmcp.services import connect, connect_phone, two_step
from notesmcp.services import items as item_service
from notesmcp.services import sources as source_service
from notesmcp.services.api_keys import ExistingKey, LabelledKey
from notesmcp.services.guards import UnknownSourceError
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.services.settings import (
    build_security_settings,
    check_new_password,
    database_line,
    rotate_master_key,
)
from notesmcp.web import state as app_state
from notesmcp.web.api._responses import answer_created, if_match, send_etag
from notesmcp.web.deps import Agg, Flag, needs_person, needs_scope, read_flag
from notesmcp.web.schemas import (
    ApiKeyRowResponse,
    ApiKeysResponse,
    AppearanceResponse,
    ConnectAiResponse,
    ConnectClientResponse,
    ConnectClientsResponse,
    ConnectPhoneResponse,
    DatabaseInfoResponse,
    DisconnectSourceResponse,
    EnvOverrideResponse,
    KeptKeyResponse,
    KeyActionGroupResponse,
    KeyGroupChoiceResponse,
    KeyProjectRequest,
    KeyProjectResponse,
    MasterKeyInfoResponse,
    McpSettingsResponse,
    MintedKeyResponse,
    MyNameResponse,
    PasswordStateResponse,
    PhoneTabsResponse,
    ReloginResponse,
    SaveSourceResponse,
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


# Another account's token would send what agents write somewhere else, so a person decides.
@router.post(
    "/sources/{name}",
    dependencies=[needs_scope("admin"), needs_person("change a source's sign-in")],
)
async def settings_save_source(
    svc: Agg,
    name: str,
    values: Annotated[dict[str, str], Body(embed=True)],
    clear: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> SaveSourceResponse:
    """Test the credentials against the provider, store them, and rebuild the source.

    A blank value keeps the stored one; an optional field listed in ``clear`` is removed.
    """
    schema = _editable_schema(svc, name)
    to_clear = frozenset(_fields_to_clear(schema, values, clear or []))
    saved = await source_service.save_credentials(svc, schema, values, to_clear=to_clear)
    return SaveSourceResponse(
        ok=True,
        latency_ms=saved.health.latency_ms,
        cleared=saved.cleared,
        warnings=list(saved.health.warnings),
        env_overrides=[
            EnvOverrideResponse(field=key, env_var=schema.field(key).env_var)
            for key in saved.env_overrides
        ],
    )


@router.delete(
    "/sources/{name}",
    dependencies=[needs_scope("admin"), needs_person("disconnect a source")],
)
async def settings_disconnect_source(
    svc: Agg,
    name: str,
    purge_items: bool = False,
) -> DisconnectSourceResponse:
    """Remove a source's stored credentials; its cached items are kept unless purged."""
    schema = _editable_schema(svc, name)
    result = await source_service.disconnect_source(svc, schema, purge_items=purge_items)
    return DisconnectSourceResponse(
        ok=True,
        removed_fields=result.removed_fields,
        items_purged=result.items_purged,
        items_kept=result.items_kept,
        configured=svc.is_configured(name),
        env_overrides=[
            EnvOverrideResponse(field=key, env_var=schema.field(key).env_var)
            for key in result.env_fields
        ],
    )


def _editable_schema(svc: AggregatorService, name: str) -> CredentialSchema:
    sources = dict(svc.iter_sources())
    if name not in sources:
        raise UnknownSourceError(f"no source called {name!r}")
    if svc.credential_store.is_locked:
        raise ConfigError("Your source credentials are locked: set NOTESMCP_MASTER_KEY.")
    schema = source_service.credential_schema_for(name, sources[name])
    if schema is None:
        raise ValidationError(field="name", reason=f"no credential schema for {name}")
    return schema


def _fields_to_clear(
    schema: CredentialSchema, values: dict[str, str], clear: list[str]
) -> set[str]:
    keys = {f.key for f in schema.fields}
    for key in clear:
        # Named as a save names a field: the source's title for an unknown key, else the label.
        if key not in keys:
            raise ValidationError(field="clear", reason=f"{schema.title} has no field {key!r}")
        field = schema.field(key)
        if field.required:
            reason = f"{field.label} is required and cannot be cleared"
            raise ValidationError(field="clear", reason=reason)
        if (values.get(key) or "").strip():
            reason = f"{field.label} has a value and is also cleared"
            raise ValidationError(field="clear", reason=reason)
    return set(clear)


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


@router.get("/connect-ai")
async def settings_connect_ai_clients(svc: Agg) -> ConnectClientsResponse:
    """The AI tools the Connect wizard knows, with the no-key text for one on this computer."""
    local = connect.local_base_url(svc.settings.web_port)
    return ConnectClientsResponse(
        clients=[
            ConnectClientResponse(
                id=c.id, title=c.title, where=c.where, local_text=connect.snippet(c, local, None)
            )
            for c in connect.CLIENTS
        ],
        group_choices=[KeyGroupChoiceResponse(key=k, label=v) for k, v in GROUP_LABELS.items()],
    )


@router.post("/connect-ai")
async def settings_connect_ai(
    request: Request,
    svc: Agg,
    client: Annotated[str, Body(embed=True)],
    projects: Annotated[list[KeyProjectRequest] | None, Body(None, embed=True)] = None,
    action_groups: Annotated[list[str] | None, Body(None, embed=True)] = None,
    kind: Annotated[Literal["agent", "person"], Body("agent", embed=True)] = "agent",
    existing: Annotated[ExistingKey, Body("keep", embed=True)] = "keep",
    replaces: Annotated[str | None, Body(None, embed=True)] = None,
) -> ConnectAiResponse:
    """Create a key for one AI tool, optionally limited to some projects and actions; the setup
    text carries it, shown once. ``kind="person"`` makes its changes apply directly.

    A tool that already uses a key keeps it and no key is made (``kept``), unless ``existing`` is
    ``another``, or ``replace`` with the key it replaces as ``replaces``: that key keeps working
    until the new one is first used.
    """
    chosen = connect.client_for(client)
    if chosen is None:
        raise ValidationError(field="client", reason="unknown client")
    if kind == "person" and (projects or action_groups):
        raise ValidationError(field="kind", reason="limits are for an AI tool's (agent) key")
    label = connect.label_for(chosen)
    known = all_action_names(request.app)
    got = await key_service.key_for_label(
        svc,
        label=label,
        existing=existing,
        replaces=replaces,
        make=lambda: key_service.mint(
            svc,
            label=label,
            scope="write",
            expires_at=None,
            kind=kind,
            projects=_project_pairs(projects),
            action_groups=action_groups,
            known_actions=known,
        ),
    )
    reply = {"client": chosen.id, "title": chosen.title, "where": chosen.where}
    if got.minted is None:
        return ConnectAiResponse(
            **reply,
            format=chosen.format,
            text=None,
            key_prefix=None,
            kept=_kept(got),
            note=(
                f"{chosen.title} already has a key in use, so no new key was made. Its setup "
                "text was shown when the key was made. Replace the key to get new setup text; "
                f"the old key keeps working until {chosen.title} connects with the new one."
            ),
        )
    base = str(request.base_url).rstrip("/")
    handover = (
        f" The old key stops working once {chosen.title} connects with this one."
        if existing == "replace"
        else ""
    )
    return ConnectAiResponse(
        **reply,
        format=chosen.format,
        text=connect.snippet(chosen, base, got.minted.token),
        key_prefix=got.minted.prefix,
        kept=None,
        note=(
            "Shown once. Its changes apply directly and count as yours."
            if kind == "person"
            else "Shown once. Its changes appear in Inbox and Activity for you to Keep or Revert."
        )
        + handover,
    )


def _kept(got: LabelledKey) -> KeptKeyResponse | None:
    key = got.kept
    if key is None:
        return None
    return KeptKeyResponse(
        prefix=key.prefix,
        kind=key.kind,
        created_at=key.created_at,
        last_used_at=key.last_used_at,
    )


@router.post("/connect-phone", dependencies=[needs_person("make a phone key")])
async def settings_connect_phone(
    request: Request,
    svc: Agg,
    existing: Annotated[ExistingKey, Body("keep", embed=True)] = "keep",
    replaces: Annotated[str | None, Body(None, embed=True)] = None,
    admin: Annotated[Flag, Body(False, embed=True)] = False,
) -> ConnectPhoneResponse:
    """Create a person key for the phone app; return its QR code and the address to use.

    ``admin`` makes a key that also runs this server's agents; the app then always locks.

    No key is made when a phone cannot reach the server (it listens on this computer only). A key
    from an earlier click that was never used is replaced, so clicking again does not pile up keys.
    A key a phone already uses is kept and no code is shown (``kept``), unless ``existing`` is
    ``another`` (a second phone), or ``replace`` with the key it replaces as ``replaces``: that
    phone keeps working until the new code is scanned.
    """
    bind_host = request.app.state.settings.web_host
    candidates = connect_phone.reachable_addresses(bind_host, await connect_phone.local_addresses())
    base, reachable = connect_phone.phone_base_url(str(request.base_url), candidates)
    if not reachable:
        return ConnectPhoneResponse(
            reachable=False,
            address=base,
            link=None,
            qr_svg=None,
            other_addresses=[],
            key_prefix=None,
            kept=None,
            note=(
                "A phone cannot reach NotesMCP yet: it is open on this computer only. In Settings, "
                "Access, choose My home network, then try again. No key was created."
            ),
        )
    others = [connect_phone.with_host(base, a) for a in candidates]
    got = await connect_phone.phone_key(
        svc, existing, replaces, admin=read_flag(admin, "admin", default=False)
    )
    if got.minted is None:
        return ConnectPhoneResponse(
            link=None,
            qr_svg=None,
            address=base,
            reachable=True,
            other_addresses=others,
            key_prefix=None,
            kept=_kept(got),
            note=(
                "A phone already uses a key, so no new key was made. Connect another phone, or "
                "replace the key; the phone using it keeps working until the new code is scanned."
            ),
        )
    link = connect_phone.deep_link(base, got.minted.token)
    return ConnectPhoneResponse(
        link=link,
        qr_svg=connect_phone.qr_svg(link),
        address=base,
        reachable=True,
        other_addresses=others,
        key_prefix=got.minted.prefix,
        kept=None,
        note="Shown once. Scan it with the NotesMCP app (Connect screen) or your phone camera."
        + (" The old key stops working once it connects." if existing == "replace" else ""),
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


# --- API keys ---------------------------------------------------------------------------------


@router.get("/api-keys")
async def settings_keys_list(
    svc: Agg, limit: int = 100, cursor: str | None = None, include_revoked: bool = False
) -> ApiKeysResponse:
    """Keys minted on this server, expired ones included; a key revoked over 30 days ago only
    with ``include_revoked=true``."""
    keys = await key_service.list_keys(svc, include_revoked=include_revoked)
    page = paged_window(
        keys, cursor, clip_limit(limit), query_fingerprint("api_keys", include_revoked)
    )
    limits = await key_service.describe_limits(svc, page.window)
    return ApiKeysResponse.paged(
        page,
        fence_notice=key_service.fence_notice(keys),
        group_choices=[KeyGroupChoiceResponse(key=k, label=v) for k, v in GROUP_LABELS.items()],
        items=[
            ApiKeyRowResponse(
                prefix=k.prefix,
                label=k.label,
                scope=k.scope,
                kind=k.kind,
                created_at=k.created_at,
                last_used_at=k.last_used_at,
                expires_at=k.expires_at,
                revoked_at=k.revoked_at,
                expired=k.is_expired,
                **_limits_fields(limits[k.prefix]),
            )
            for k in page.window
        ],
    )


@router.post("/api-keys")
async def settings_keys_mint(
    request: Request,
    svc: Agg,
    label: Annotated[str, Body(embed=True)],
    scope: Annotated[str, Body(embed=True)] = "write",
    expires_days: Annotated[int | None, Body(None, embed=True)] = None,
    kind: Annotated[str, Body(embed=True)] = "agent",
    projects: Annotated[list[KeyProjectRequest] | None, Body(None, embed=True)] = None,
    action_groups: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> MintedKeyResponse:
    """Mint a key; the token is returned once and never stored in clear.

    An agent key may be limited to ``projects`` (each read or write; empty means every project)
    and to ``action_groups`` (Read is always included; null means every action its scope allows).
    """
    expires_at = key_service.expiry_after(expires_days, now=svc.clock())
    minted = await key_service.mint(
        svc,
        label=label,
        scope=scope,
        expires_at=expires_at,
        kind=kind,
        projects=_project_pairs(projects),
        action_groups=action_groups,
        known_actions=all_action_names(request.app),
    )
    answer_created()
    return MintedKeyResponse(
        prefix=minted.prefix, label=minted.label, token=minted.token, kind=kind
    )


@router.patch(
    "/api-keys/{prefix}/fence",
    dependencies=[needs_scope("admin"), needs_person("change a key's projects and actions")],
)
async def settings_keys_set_fence(
    request: Request,
    svc: Agg,
    prefix: str,
    projects: Annotated[list[KeyProjectRequest], Body(embed=True)],
    action_groups: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> ApiKeyRowResponse:
    """Replace an agent key's projects and action groups; its next call uses them."""
    key = await key_service.set_limits(
        svc,
        prefix,
        projects=_project_pairs(projects),
        action_groups=action_groups,
        known_actions=all_action_names(request.app),
    )
    limits = (await key_service.describe_limits(svc, [key]))[key.prefix]
    return ApiKeyRowResponse(
        prefix=key.prefix,
        label=key.label,
        scope=key.scope,
        kind=key.kind,
        created_at=key.created_at,
        last_used_at=key.last_used_at,
        expires_at=key.expires_at,
        revoked_at=key.revoked_at,
        expired=key.is_expired,
        **_limits_fields(limits),
    )


def _project_pairs(projects: list[KeyProjectRequest] | None) -> list[tuple[str, str]]:
    return [(p.project_id, p.access) for p in projects or []]


def _limits_fields(limits: key_service.KeyLimitsView) -> dict[str, Any]:
    return {
        "projects": [KeyProjectResponse(**p) for p in limits["projects"]],
        "action_groups": None
        if limits["action_groups"] is None
        else [KeyActionGroupResponse.model_validate(g) for g in limits["action_groups"]],
        "reach": limits["reach"],
    }


@router.delete("/api-keys/current", status_code=204)
async def settings_keys_revoke_own(svc: Agg) -> None:
    """End the key this call is made with. Any key may end itself; a phone does when signing out."""
    await key_service.revoke_own(svc)


@router.delete("/api-keys/{prefix}", status_code=204)
async def settings_keys_revoke(svc: Agg, prefix: str) -> None:
    if not await key_service.revoke(svc, prefix=prefix):
        from notesmcp.core.errors import NotFoundError

        raise NotFoundError(f"no key with prefix {prefix!r}")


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


@router.post("/sign-in-codes/setup", dependencies=[needs_person("set up sign-in codes")])
async def settings_two_step_setup(request: Request, svc: Agg) -> TwoStepSetupResponse:
    """A new authenticator secret to scan; sign-in codes start once a code from it is confirmed."""
    account = urlsplit(str(request.base_url)).hostname or "NotesMCP"
    setup = await two_step.begin_two_step(svc, resolve_master_key(request), account)
    return TwoStepSetupResponse(
        secret=setup.secret,
        uri=setup.uri,
        qr_svg=connect_phone.qr_svg(setup.uri, title="QR code for your authenticator app"),
    )


@router.post("/sign-in-codes/confirm", dependencies=[needs_person("turn on sign-in codes")])
async def settings_two_step_confirm(
    request: Request, svc: Agg, code: Annotated[str, Body(embed=True)]
) -> TwoStepCodesResponse:
    """Turn sign-in codes on with a code from the app; answers the recovery codes, shown once."""
    codes = await two_step.confirm_two_step(svc, resolve_master_key(request), code)
    return TwoStepCodesResponse(recovery_codes=codes)


@router.post("/sign-in-codes/off", dependencies=[needs_person("turn off sign-in codes")])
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
