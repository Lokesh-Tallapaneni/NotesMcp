"""API keys: list, mint, limit and revoke them, and the keys made for an AI tool or a phone.

HTTP only. ``SettingsAuthMiddleware`` gates every route here like a settings route: a session or an
admin key, and a CSRF token for a browser's writes; any key may end itself (``DELETE /current``) and
a phone's may say which phone it is (``PATCH /current``).
"""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Request

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.security.actions import GROUP_LABELS, all_action_names
from notesmcp.security.api_keys import APIKey
from notesmcp.services import agents as service
from notesmcp.services import api_keys as key_service
from notesmcp.services import connect, connect_phone
from notesmcp.services.api_keys import ExistingKey, LabelledKey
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
    PhoneAddressResponse,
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
    found = await key_service.page_keys(
        svc, include_revoked=include_revoked, limit=limit, cursor=cursor
    )
    page = found.page
    limits = await key_service.describe_limits(svc, page.window)
    return ApiKeysResponse.paged(
        page,
        fence_notice=found.fence_notice,
        group_choices=_group_choices(),
        items=[_key_row(k, limits[k.prefix]) for k in page.window],
    )


@router.post("", dependencies=[needs_scope("admin")])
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
    return _key_row(key, limits)


def _project_pairs(projects: list[KeyProjectRequest] | None) -> list[tuple[str, str]]:
    return [(p.project_id, p.access) for p in projects or []]


def _key_row(key: APIKey, limits: key_service.KeyLimitsView) -> ApiKeyRowResponse:
    groups = limits["action_groups"]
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
        projects=[KeyProjectResponse(**p) for p in limits["projects"]],
        action_groups=None
        if groups is None
        else [KeyActionGroupResponse.model_validate(g) for g in groups],
        reach=limits["reach"],
        phone=connect_phone.is_phone_key(key),
        device_name=key.device_name,
    )


def _group_choices() -> list[KeyGroupChoiceResponse]:
    return [KeyGroupChoiceResponse(key=k, label=v) for k, v in GROUP_LABELS.items()]


@router.patch("/current", status_code=204)
async def settings_keys_name_own(svc: Agg, device_name: Annotated[str, Body(embed=True)]) -> None:
    """Name the phone this call is made from; the app does when it connects."""
    await connect_phone.name_own_phone(svc, device_name)


@router.delete("/current", status_code=204)
async def settings_keys_revoke_own(svc: Agg) -> None:
    """End the key this call is made with. Any key may end itself; a phone does when signing out."""
    await key_service.revoke_own(svc)


@router.delete("/{prefix}", status_code=204)
async def settings_keys_revoke(svc: Agg, prefix: str) -> None:
    if not await key_service.revoke(svc, prefix=prefix):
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
        group_choices=_group_choices(),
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
    until the new one is first used, and passes on each limit not given here.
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
        kind=kind,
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
        + (await _kept_limits_note(svc, got.minted.prefix) if got.kept_limits else "")
        + handover,
    )


async def _kept_limits_note(svc: Agg, prefix: str) -> str:
    reach = await key_service.describe_reach(svc, prefix)
    return f" It keeps the old key's limits{f': {reach}' if reach else ''}."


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


@router.get("/phone")
async def settings_phone_address(request: Request) -> PhoneAddressResponse:
    """The address a phone would connect to, and whether a phone can reach it at all."""
    address, reachable = await _phone_address(request)
    return PhoneAddressResponse(reachable=reachable, address=address)


@router.post("/phone", dependencies=[needs_person("make a phone key")])
async def settings_connect_phone(
    request: Request,
    svc: Agg,
    admin: Annotated[Flag, Body(False, embed=True)] = False,
) -> ConnectPhoneResponse:
    """Create a person key for one more phone; return its QR code and the address to use.

    ``admin`` makes a key that also runs this server's agents; the app then always locks. Phones
    already connected keep their keys; a key from an earlier code that was never used is replaced,
    so showing the code again does not pile up keys. No key is made when a phone cannot reach the
    server (it listens on this computer only).
    """
    with_agents = read_flag(admin, "admin", default=False)
    address, reachable = await _phone_address(request)
    if not reachable:
        return ConnectPhoneResponse(
            reachable=False, address=address, link=None, qr_svg=None, key_prefix=None
        )
    minted = await connect_phone.mint_phone_key(svc, admin=with_agents)
    link = connect_phone.deep_link(address, minted.token)
    return ConnectPhoneResponse(
        reachable=True,
        address=address,
        link=link,
        qr_svg=connect_phone.qr_svg(link, fits_box=True),
        key_prefix=minted.prefix,
    )


async def _phone_address(request: Request) -> tuple[str, bool]:
    bind_host = request.app.state.settings.web_host
    candidates = connect_phone.reachable_addresses(bind_host, await connect_phone.local_addresses())
    return connect_phone.phone_base_url(str(request.base_url), candidates)


__all__ = ["router"]
