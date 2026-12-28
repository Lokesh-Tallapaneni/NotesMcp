"""Apps connected through OAuth: the approval page's data and answer.

HTTP only. ``SettingsAuthMiddleware`` gates every route here like a settings route, and a pending
request answers only to the browser session that opened its page.
"""

from __future__ import annotations

import time
from typing import Annotated, Literal

from veloce import APIRouter, Body, Request

from notesmcp.core.errors import NotFoundError
from notesmcp.security.actions import GROUP_LABELS, all_action_names
from notesmcp.security.oauth import AUTHORIZE_PATH
from notesmcp.security.oauth_approvals import PendingApproval
from notesmcp.security.request_context import session_digest
from notesmcp.services import api_keys as key_service
from notesmcp.services import connected_apps as service
from notesmcp.web import state as app_state
from notesmcp.web.deps import Agg, RequiredFlag, needs_person, needs_scope
from notesmcp.web.schemas import (
    AppAnswerResponse,
    AppLimitsResponse,
    AppRequestResponse,
    ConnectedAppResponse,
    ConnectedAppsResponse,
    KeyActionGroupResponse,
    KeyGroupChoiceResponse,
    KeyProjectRequest,
    KeyProjectResponse,
)

router = APIRouter(prefix="/settings/connected-apps", tags=["settings"])


def _waiting(request: Request, form: str) -> PendingApproval:
    found = app_state.pending_approvals(request.app).get(
        form, session=session_digest(request), now=time.monotonic()
    )
    if found is None:
        raise NotFoundError(service.REQUEST_OVER)
    return found


@router.get("", dependencies=[needs_scope("admin")])
async def connected_apps_list(request: Request, svc: Agg) -> ConnectedAppsResponse:
    """The apps connected through OAuth, and the address another one is given to connect."""
    address = app_state.oauth_address(request.app)
    store = app_state.settings_store(request)
    rules = await store.snapshot() if store is not None else None
    allowlist = rules is not None and (rules.allowed_ips or rules.allowed_origins)
    return ConnectedAppsResponse.whole(
        [_app(a) for a in await service.list_apps(svc, address)],
        address=address.resource if address else None,
        off_reason=None if address else service.OFF_REASON,
        allowlist_note=service.ALLOWLIST_NOTE if address and allowlist else None,
    )


@router.delete("/{connection_id}", status_code=204, dependencies=[needs_scope("admin")])
async def connected_apps_disconnect(svc: Agg, connection_id: str) -> None:
    await service.disconnect(svc, connection_id)


def _app(app: service.ConnectedApp) -> ConnectedAppResponse:
    projects, groups = _limits(app.limits)
    return ConnectedAppResponse(
        id=app.id,
        key_prefix=app.key.prefix,
        name=app.key.label,
        return_to=app.return_to,
        scope=app.key.scope,
        projects=projects,
        action_groups=groups,
        reach=app.limits["reach"],
        created_at=app.created_at,
        last_used_at=app.key.last_used_at,
        works=app.works,
        projects_gone=app.key.projects_gone,
    )


def _limits(
    limits: key_service.KeyLimitsView,
) -> tuple[list[KeyProjectResponse], list[KeyActionGroupResponse] | None]:
    groups = limits["action_groups"]
    return (
        [KeyProjectResponse(**p) for p in limits["projects"]],
        None if groups is None else [KeyActionGroupResponse.model_validate(g) for g in groups],
    )


@router.get("/requests/{form}")
async def connected_apps_request(request: Request, svc: Agg, form: str) -> AppRequestResponse:
    """What the owner may choose for the app asking to connect."""
    waiting = _waiting(request, form)
    key = await service.get_last_key(svc, waiting.client_id)
    previous = None
    if key is not None:
        projects, groups = _limits((await key_service.describe_limits(svc, [key]))[key.prefix])
        previous = AppLimitsResponse(
            label=key.label,
            scope=key.scope,
            projects=projects,
            action_groups=groups,
            connected=key.revoked_at is None,
            projects_gone=key.projects_gone,
        )
    return AppRequestResponse(
        may_write=waiting.may_write,
        group_choices=[KeyGroupChoiceResponse(key=k, label=v) for k, v in GROUP_LABELS.items()],
        previous=previous,
    )


@router.post("/approve", dependencies=[needs_scope("admin"), needs_person("connect an app")])
async def connected_apps_approve(
    request: Request,
    svc: Agg,
    form: Annotated[str, Body(embed=True)],
    allow: Annotated[RequiredFlag, Body(embed=True)],
    label: Annotated[str, Body(embed=True)] = "",
    scope: Annotated[Literal["read", "write"], Body(embed=True)] = "read",
    projects: Annotated[list[KeyProjectRequest] | None, Body(None, embed=True)] = None,
    action_groups: Annotated[list[str] | None, Body(None, embed=True)] = None,
) -> AppAnswerResponse:
    """Connect the app with these limits, or refuse it; the address that tells the app.

    The app may have asked for less than ``scope``; it never gets more than it asked for.
    """
    waiting = _waiting(request, form)
    address = app_state.oauth_address(request.app)
    if address is None:
        raise NotFoundError("Apps cannot sign in to this server.")
    async with waiting.lock:
        if not waiting.answered:
            connection_id = None
            if allow:
                connection_id = await service.connect(
                    svc,
                    client_id=waiting.client_id,
                    redirect_uri=waiting.redirect_uri,
                    resource=address.resource,
                    label=label,
                    scope=scope if waiting.may_write else "read",
                    projects=[(p.project_id, p.access) for p in projects or []],
                    action_groups=action_groups,
                    known_actions=all_action_names(request.app),
                )
            app_state.pending_approvals(request.app).decide(
                waiting, connection_id=connection_id, now=time.monotonic()
            )
    return AppAnswerResponse(location=f"{AUTHORIZE_PATH}?{waiting.query}&approval={form}")


__all__ = ["router"]
