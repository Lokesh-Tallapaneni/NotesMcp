"""API keys: list, mint, limit and revoke them, and the keys made for an AI tool or a phone.

HTTP only. ``SettingsAuthMiddleware`` gates every route here like a settings route: a session or an
admin key, and a CSRF token for a browser's writes; any key may end itself (``DELETE /current``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from veloce import APIRouter, Body, Request

from notesmcp.core.errors import ValidationError
from notesmcp.security.actions import GROUP_LABELS, all_action_names
from notesmcp.services import agents as service
from notesmcp.services import api_keys as key_service
from notesmcp.services import connect, connect_phone
from notesmcp.services.api_keys import ExistingKey, LabelledKey
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web.api._responses import answer_created
from notesmcp.web.deps import Agg, Flag, needs_person, needs_scope, read_flag
from notesmcp.web.schemas import (
    ApiKeyRowResponse,
    ApiKeysResponse,
    ConnectAiResponse,
    ConnectClientResponse,
    ConnectClientsResponse,
    ConnectedKeysResponse,
    ConnectPhoneResponse,
    KeptKeyResponse,
    KeyActionGroupResponse,
    KeyGroupChoiceResponse,
    KeyProjectRequest,
    KeyProjectResponse,
    MintedKeyResponse,
)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("/connected", dependencies=[needs_scope("admin")])
async def api_connected_keys(
    agg: Agg,
    limit: int = 100,
    cursor: str | None = None,
) -> ConnectedKeysResponse:
    """Active API keys with their scope, last use and last change (who is connected)."""
    return ConnectedKeysResponse.model_validate(await service.connected_keys(agg, limit, cursor))


# --- keys ---------------------------------------------------------------------------------


@router.get("")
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


@router.post("")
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
    "/{prefix}/fence",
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


@router.delete("/current", status_code=204)
async def settings_keys_revoke_own(svc: Agg) -> None:
    """End the key this call is made with. Any key may end itself; a phone does when signing out."""
    await key_service.revoke_own(svc)


@router.delete("/{prefix}", status_code=204)
async def settings_keys_revoke(svc: Agg, prefix: str) -> None:
    if not await key_service.revoke(svc, prefix=prefix):
        from notesmcp.core.errors import NotFoundError

        raise NotFoundError(f"no key with prefix {prefix!r}")


@router.get("/ai")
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


@router.post("/ai")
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


@router.post("/phone", dependencies=[needs_person("make a phone key")])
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


__all__ = ["router"]
