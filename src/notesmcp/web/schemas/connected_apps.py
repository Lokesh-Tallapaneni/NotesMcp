from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields
from notesmcp.web.schemas.settings import (
    KeyActionGroupResponse,
    KeyGroupChoiceResponse,
    KeyProjectResponse,
)


class AppLimitsResponse(WireModel):
    """What a connected app may do, in the same terms as an API key's limits."""

    label: str
    scope: str
    projects: list[KeyProjectResponse]
    action_groups: list[KeyActionGroupResponse] | None
    # False once it was disconnected; its limits still fill the page.
    connected: bool
    # Every project it was limited to is gone, so the owner has to choose again.
    projects_gone: bool


class AppRequestResponse(WireModel):
    """What the approval page needs to offer; ``previous`` is set when the app was connected."""

    may_write: bool
    group_choices: list[KeyGroupChoiceResponse]
    previous: AppLimitsResponse | None


class ConnectedAppResponse(WireModel):
    id: str
    # Its limits are changed at ``PATCH /api-keys/{key_prefix}/fence``, like any key's.
    key_prefix: str
    name: str
    return_to: str
    scope: str
    projects: list[KeyProjectResponse]
    action_groups: list[KeyActionGroupResponse] | None
    reach: str
    created_at: str
    last_used_at: str | None
    works: bool
    projects_gone: bool


class ConnectedAppsResponse(PageFields):
    items: list[ConnectedAppResponse]
    # What an app is given to connect; null while signing in is off, and ``off_reason`` says why.
    address: str | None
    off_reason: str | None
    allowlist_note: str | None


class AppAnswerResponse(WireModel):
    """Where the browser goes next, back to the app."""

    location: str
