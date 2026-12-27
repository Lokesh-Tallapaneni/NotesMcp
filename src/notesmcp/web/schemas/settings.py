"""Settings: sources, MCP clients, security, keys and the password."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from notesmcp.web.schemas._base import WireModel, drop_generated_titles
from notesmcp.web.schemas.common import PageFields


class EnvOverrideResponse(WireModel):
    """A credential field an environment variable still sets, whatever is saved."""

    field: str
    env_var: str


class SettingsSourceFieldResponse(WireModel):
    key: str
    label: str
    kind: str
    required: bool
    help: str | None
    env_var: str
    # env (set by the environment), saved or unset.
    state: str


class SettingsSourceCardResponse(WireModel):
    name: str
    title: str
    kind: Literal["service", "file_feed"]
    fields: list[SettingsSourceFieldResponse]


class SettingsSourcesResponse(PageFields):
    locked: bool
    items: list[SettingsSourceCardResponse]


class SaveSourceResponse(WireModel):
    ok: bool
    latency_ms: int | None
    cleared: list[str]
    warnings: list[str]
    env_overrides: list[EnvOverrideResponse]


class DisconnectSourceResponse(WireModel):
    ok: bool
    removed_fields: list[str]
    items_purged: int
    items_kept: int
    configured: bool
    env_overrides: list[EnvOverrideResponse]


class McpSettingsResponse(WireModel):
    """The published tool profile and ready-to-paste client configs (read-only)."""

    toolset: str
    core_tools: int
    http_config: dict[str, Any]
    stdio_config: dict[str, Any]


class ConnectClientResponse(WireModel):
    id: str
    title: str
    where: str
    # The text for this tool on this computer: no key, since local callers are trusted.
    local_text: str


class ConnectClientsResponse(WireModel):
    clients: list[ConnectClientResponse]
    # The action groups a tool's key may be limited to, as in the API keys list.
    group_choices: list[KeyGroupChoiceResponse]


class KeptKeyResponse(WireModel):
    """The key a tool already uses, kept instead of making another."""

    prefix: str
    kind: str
    created_at: str
    last_used_at: str | None


class ConnectAiResponse(WireModel):
    """A key made for one AI tool, with the setup text that carries it (shown once); or, when
    the tool already uses a key, that key (``kept``) and no text."""

    client: str
    title: str
    where: str
    format: str
    text: str | None
    key_prefix: str | None
    kept: KeptKeyResponse | None
    note: str


class ConnectPhoneResponse(WireModel):
    """The phone app's link and QR code; empty when a phone cannot reach this server."""

    reachable: bool
    address: str
    link: str | None
    qr_svg: str | None
    key_prefix: str | None


class PhoneAddressResponse(WireModel):
    """Where a phone would connect, and whether it can (not when only this computer can)."""

    reachable: bool
    address: str


class SecuritySettingsResponse(WireModel):
    allowed_origins: list[str]
    allowed_ips: list[str]
    require_master_key_for_dashboard: bool
    trust_proxy_headers: bool


class AppearanceResponse(WireModel):
    """The palette every page is drawn in: graphite, paper or console."""

    palette: str


class PhoneTabsResponse(WireModel):
    """The tabs on the phone bar, in the Menu's order; Menu follows them."""

    tabs: list[str]


class MyNameResponse(WireModel):
    """The owner's name that "assigned to me" matches on local items (empty when not set)."""

    name: str


class KeyProjectRequest(BaseModel):
    """One project a key may reach, and whether it may change things there."""

    model_config = ConfigDict(extra="forbid", strict=True, json_schema_extra=drop_generated_titles)

    project_id: str
    access: Literal["read", "write"]


class KeyProjectResponse(WireModel):
    project_id: str
    path: str
    access: str


class KeyActionGroupResponse(WireModel):
    key: str
    label: str
    state: Literal["all", "some", "none"]


class ApiKeyRowResponse(WireModel):
    prefix: str
    label: str
    scope: str
    kind: str
    created_at: str
    last_used_at: str | None
    expires_at: str | None
    revoked_at: str | None
    expired: bool
    # Empty: the key reaches every project. Null groups: every action its scope allows.
    projects: list[KeyProjectResponse]
    action_groups: list[KeyActionGroupResponse] | None
    reach: str
    # A phone's key, listed in Settings, Phone; its name is null until the app sends it.
    phone: bool
    device_name: str | None


class KeyGroupChoiceResponse(WireModel):
    key: str
    label: str


class ApiKeysResponse(PageFields):
    items: list[ApiKeyRowResponse]
    # The action groups a key may be limited to, in the order the dialog lists them.
    group_choices: list[KeyGroupChoiceResponse]
    # Set while a fenced key is live and local callers may still skip keys.
    fence_notice: str | None


class MintedKeyResponse(WireModel):
    """A new key; the token is shown once and never stored in clear."""

    prefix: str
    label: str
    token: str
    kind: str


class PasswordStateResponse(WireModel):
    set: bool


class TwoStepStateResponse(WireModel):
    """Whether sign-in asks for a code, and how many recovery codes are left."""

    on: bool
    recovery_left: int


class TwoStepSetupResponse(WireModel):
    """What to put in an authenticator app: scan ``qr_svg`` or type ``secret``."""

    secret: str
    uri: str
    qr_svg: str


class TwoStepCodesResponse(WireModel):
    """Recovery codes, each good once; shown now and never again."""

    recovery_codes: list[str]


class ReloginResponse(WireModel):
    """The change worked and every browser must sign in again."""

    ok: bool
    relogin: bool


class DatabaseInfoResponse(WireModel):
    """The database the server keeps its data in, named without credentials."""

    database: str


class MasterKeyInfoResponse(WireModel):
    source: str
    path: str
