"""Settings: sources, MCP clients, security, keys and the password."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import WireModel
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
    fields: list[SettingsSourceFieldResponse]


class SettingsSourcesResponse(WireModel):
    locked: bool
    sources: list[SettingsSourceCardResponse]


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


class ConnectClientsResponse(WireModel):
    clients: list[ConnectClientResponse]


class ConnectAiResponse(WireModel):
    """A key made for one AI tool, with the setup text that carries it (shown once)."""

    client: str
    title: str
    where: str
    format: str
    text: str
    key_prefix: str
    note: str


class ConnectPhoneResponse(WireModel):
    """The phone app's link and QR code; empty when a phone cannot reach this server."""

    reachable: bool
    address: str
    link: str | None
    qr_svg: str | None
    other_addresses: list[str]
    key_prefix: str | None
    note: str


class SecuritySettingsResponse(WireModel):
    allowed_origins: list[str]
    allowed_ips: list[str]
    require_master_key_for_dashboard: bool
    trust_proxy_headers: bool


class AppearanceResponse(WireModel):
    """The palette every page is drawn in: graphite, paper or console."""

    palette: str


class MyNameResponse(WireModel):
    """The owner's name that "assigned to me" matches on local items (empty when not set)."""

    name: str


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


class ApiKeysResponse(PageFields):
    items: list[ApiKeyRowResponse]


class MintedKeyResponse(WireModel):
    """A new key; the token is shown once and never stored in clear."""

    prefix: str
    label: str
    token: str
    kind: str


class PasswordStateResponse(WireModel):
    set: bool


class ReloginResponse(WireModel):
    """The change worked and every browser must sign in again."""

    ok: bool
    relogin: bool


class MasterKeyInfoResponse(WireModel):
    source: str
    path: str


class AssigneesResponse(WireModel):
    assignees: list[str]
