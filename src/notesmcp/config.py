from __future__ import annotations

import logging
import os
import sys
import tomllib
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, get_args
from zoneinfo import ZoneInfoNotFoundError

from platformdirs import user_data_dir
from pydantic import (
    BaseModel,
    Field,
    PrivateAttr,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from notesmcp.core.clock import load_zone
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import LOCAL_SOURCE
from notesmcp.credentials.master_key import default_config_dir
from notesmcp.providers.context import ProviderSettings
from notesmcp.registry import lookup
from notesmcp.storage.contract import Backend
from notesmcp.storage.url import DatabaseUrl, parse_database_url

logger = logging.getLogger(__name__)


def _default_sqlite_path() -> Path:
    return Path(user_data_dir("notesmcp", appauthor=False)) / "notes.db"


DEFAULT_REQUEST_TIMEOUT = 30.0


def _default_timezone() -> str:
    # tzlocal 5.x raises ZoneInfoNotFoundError when the platform name can't be
    # mapped, LookupError on Windows when the registry key is missing, and
    # ValueError from tzlocal.utils when configured zones disagree.
    try:
        from tzlocal import get_localzone_name

        return get_localzone_name() or "UTC"
    except (ZoneInfoNotFoundError, LookupError, ValueError) as e:  # pragma: no cover
        logger.warning("tzlocal detection failed: %s; falling back to UTC", e)
        return "UTC"


def detect_local_zone() -> str | None:
    """This computer's IANA time zone, or None when it cannot be found or loaded."""
    try:
        from tzlocal import get_localzone_name

        name = get_localzone_name()
    except (ZoneInfoNotFoundError, LookupError, ValueError):
        return None
    if not name:
        return None
    try:
        return load_zone(name).key
    except Exception:  # an unknown or unloadable name: treated as "not found"
        return None


def _settings_field(env_var: str) -> str:
    """The flat Settings field a ``NOTESMCP_*`` variable sets."""
    return env_var.removeprefix("NOTESMCP_").lower()


def reveal(secret: SecretStr | None) -> str:
    """The text of a secret Settings field, or "" when it is unset."""
    return "" if secret is None else secret.get_secret_value()


def _unflattened_credential_vars(fields: Mapping[str, FieldInfo]) -> tuple[str, ...]:
    """Credential variables a registered provider declares without a flat Settings field."""
    return tuple(
        f.env_var
        for spec in lookup.specs()
        for f in spec.credentials.fields
        if _settings_field(f.env_var) not in fields
    )


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"{path} could not be read as TOML: {e}") from e


def config_toml_path() -> Path:
    """Where ``config.toml`` is read from: the config directory (``NOTESMCP_CONFIG_DIR``)."""
    return default_config_dir() / "config.toml"


class _ConfigTomlSource(PydanticBaseSettingsSource):
    """Settings from ``config.toml``: field names as keys; a bad file stops startup."""

    def __init__(self, settings_cls: type[BaseSettings], path: Path) -> None:
        super().__init__(settings_cls)
        self._path = path

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        path = self._path
        data = _read_toml(path)
        fields = self.settings_cls.model_fields
        # A provider's credentials need no flat field; _ProviderCredentialSource collects them.
        provider_keys = {_settings_field(v) for v in _unflattened_credential_vars(fields)}
        for key in provider_keys & set(data):
            if not isinstance(data.pop(key), str):
                raise ConfigError(f"{path}: {key} is not valid: Input should be a valid string")
        for key in _IGNORED & set(data):
            data.pop(key)
            logger.warning("setting_ignored", extra={"setting": key, "path": str(path)})
        unknown = sorted(set(data) - set(fields))
        if unknown:
            raise ConfigError(f"{path} has unknown settings: {', '.join(unknown)}")
        for name, value in data.items():
            try:
                TypeAdapter(fields[name].annotation).validate_python(value)
            except ValidationError as e:
                # The message names the key and the rule, never the value (it may be a secret).
                reason = e.errors(include_input=False)[0]["msg"]
                raise ConfigError(f"{path}: {name} is not valid: {reason}") from None
        return data


def _retired_advice(name: str, value: object) -> str | None:
    """What replaces a retired setting, or None when ``name`` is still read."""
    if name == "postgres_url":
        return "set NOTESMCP_DATABASE_URL to the same postgresql:// URL"
    if name in ("postgres_pool_min", "postgres_pool_max"):
        return "NOTESMCP_DATABASE_POOL_MAX sets the most connections a Postgres database gets"
    if name != "storage_backend":
        return None
    backend = str(value).strip().lower()
    if backend == "postgres":
        return "use NOTESMCP_SOURCES=local and NOTESMCP_DATABASE_URL=postgresql://..."
    if backend in ("sqlite", LOCAL_SOURCE, ""):
        return f"use NOTESMCP_SOURCES={LOCAL_SOURCE}"
    return f"use NOTESMCP_SOURCES={LOCAL_SOURCE},{backend}"


_RETIRED = ("postgres_url", "postgres_pool_min", "postgres_pool_max", "storage_backend")
# Read straight from the environment, not through Settings (security, agents, packaging). A
# NOTESMCP_ name that is in none of these, no field and no provider credential is a typo.
OTHER_ENV_VARS = frozenset(
    {
        "NOTESMCP_AGENT_TOKEN",
        "NOTESMCP_BRIDGE_KEY",
        "NOTESMCP_CODEX_TOKEN",
        "NOTESMCP_CONFIG_DIR",
        "NOTESMCP_MASTER_KEY",
        "NOTESMCP_PLUGINS",
        "NOTESMCP_SERVICE",
        "NOTESMCP_UPDATE_SOURCE",
    }
)


def unknown_env_vars(names: Iterable[str], fields: Iterable[str]) -> list[str]:
    """The ``NOTESMCP_*`` names among ``names`` that nothing reads (a typo, or a plugin's)."""
    known = {
        *(f"NOTESMCP_{name.upper()}" for name in (*fields, *_RETIRED)),
        *(f.env_var for spec in lookup.specs() for f in spec.credentials.fields),
        *OTHER_ENV_VARS,
    }
    return sorted({n.upper() for n in names if n.upper().startswith("NOTESMCP_")} - known)


# Never read; a config.toml that still names one starts with a warning (the environment and .env
# ignore unknown names anyway).
_IGNORED = frozenset(
    {
        "github_owner",
        "github_repo",
        "github_cache_path",
        "todoist_cache_path",
        "azure_cache_path",
        "notion_cache_path",
        "blob_cache_path",
    }
)


class _RetiredSettings(PydanticBaseSettingsSource):
    """Stops startup on a setting that is no longer read, naming what replaced it.

    Checked in the environment, ``.env`` and ``config.toml``; the value is never echoed.
    """

    def __init__(
        self, settings_cls: type[BaseSettings], dotenv: PydanticBaseSettingsSource, path: Path
    ) -> None:
        super().__init__(settings_cls)
        self._dotenv = dotenv
        self._path = path

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        dotenv_vars: Mapping[str, str | None] = getattr(self._dotenv, "env_vars", {})
        toml = _read_toml(self._path)
        for name in _RETIRED:
            variable = f"NOTESMCP_{name.upper()}"
            for shown, value in (
                (variable, os.environ.get(variable)),
                (variable, dotenv_vars.get(variable.lower())),
                (f"{self._path}: {name}", toml.get(name)),
            ):
                if value is not None:
                    raise ConfigError(f"{shown} is no longer read: {_retired_advice(name, value)}")
        return {}


# Switches that open the server to callers without a key: an operator's deliberate act, so they
# come from the process environment only. A file that set one was ignored before they were
# settings; honouring it on upgrade would open a server nobody meant to open.
# The settings that widen who is trusted: they were read from the environment only, so a value
# an old .env or config.toml held was ignored and must not start applying on upgrade.
_ENVIRONMENT_ONLY: Final = (
    "allow_unauthenticated_api",
    "disable_gating",
    "trusted_proxies",
    "trust_proxy_headers",
    "allowed_hosts",
)


class _EnvironmentOnlySettings(PydanticBaseSettingsSource):
    """Stops startup on a trust-widening switch found in ``.env`` or ``config.toml``, naming it."""

    def __init__(
        self, settings_cls: type[BaseSettings], dotenv: PydanticBaseSettingsSource, path: Path
    ) -> None:
        super().__init__(settings_cls)
        self._dotenv = dotenv
        self._path = path

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        dotenv_vars: Mapping[str, str | None] = getattr(self._dotenv, "env_vars", {})
        toml = _read_toml(self._path)
        for name in _ENVIRONMENT_ONLY:
            variable = f"NOTESMCP_{name.upper()}"
            for shown, value in (
                (f".env: {variable}", dotenv_vars.get(variable.lower())),
                (f"{self._path}: {name}", toml.get(name)),
            ):
                if value is not None:
                    raise ConfigError(
                        f"{shown} widens who the server trusts, so it is read from the process "
                        f"environment only: set {variable} there, or remove it"
                    )
        return {}


class _ProviderCredentialSource(PydanticBaseSettingsSource):
    """Credentials a provider declares without a flat field, from ``.env`` then ``config.toml``.

    The process environment needs no source here: ``Settings.configured_credential`` reads it live.
    """

    def __init__(
        self, settings_cls: type[BaseSettings], dotenv: PydanticBaseSettingsSource, path: Path
    ) -> None:
        super().__init__(settings_cls)
        self._dotenv = dotenv
        self._path = path

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        wanted = _unflattened_credential_vars(self.settings_cls.model_fields)
        toml = _read_toml(self._path)
        if _secret_names(self.settings_cls.model_fields) & toml.keys():
            _warn_when_others_can_read(self._path)
        if not wanted:
            return {}
        dotenv_vars: Mapping[str, str | None] = getattr(self._dotenv, "env_vars", {})
        found: dict[str, str] = {}
        for env_var in wanted:
            value = dotenv_vars.get(env_var.lower()) or toml.get(_settings_field(env_var))
            if isinstance(value, str) and value:
                found[env_var] = value
        return {"provider_credentials": found} if found else {}


def _secret_names(fields: Mapping[str, FieldInfo]) -> set[str]:
    """``config.toml`` keys that hold a secret: a provider's secret field or a ``SecretStr``."""
    declared = {
        _settings_field(f.env_var)
        for spec in lookup.specs()
        for f in spec.credentials.fields
        if f.kind == "secret"
    }
    typed = {
        name for name, f in fields.items() if SecretStr in (f.annotation, *get_args(f.annotation))
    }
    return declared | typed


def _warn_when_others_can_read(path: Path) -> None:
    """A token in ``config.toml`` should be its owner's alone, as ``master.key`` is."""
    if sys.platform == "win32":
        return
    try:
        mode = path.stat().st_mode
    except OSError:
        return
    if mode & 0o077:
        logger.warning(
            "config_toml_readable_by_others",
            extra={"path": str(path), "mode": oct(mode & 0o777), "fix": f"chmod 600 {path}"},
        )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NOTESMCP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # First wins: arguments, NOTESMCP_* environment, .env, config.toml, then the defaults.
        return (
            _RetiredSettings(settings_cls, dotenv_settings, config_toml_path()),
            _EnvironmentOnlySettings(settings_cls, dotenv_settings, config_toml_path()),
            init_settings,
            env_settings,
            dotenv_settings,
            _ConfigTomlSource(settings_cls, config_toml_path()),
            _ProviderCredentialSource(settings_cls, dotenv_settings, config_toml_path()),
            file_secret_settings,
        )

    # Credentials, by NOTESMCP_* variable, of providers that have no flat field (see above).
    provider_credentials: dict[str, str] = Field(default_factory=dict, exclude=True, repr=False)

    def configured_credential(self, env_var: str) -> str | None:
        """A credential set outside the saved store: the environment, then ``.env``, then
        ``config.toml``. The environment is read live, so a variable set after startup counts."""
        live = os.environ.get(env_var)
        if live:
            return live
        name = _settings_field(env_var)
        flat = getattr(self, name, None) if name in type(self).model_fields else None
        if isinstance(flat, SecretStr):
            flat = flat.get_secret_value()
        if isinstance(flat, str) and flat:
            return flat
        return self.provider_credentials.get(env_var) or None

    sqlite_path: Path = Field(default_factory=_default_sqlite_path)
    # Where uploaded attachments are stored; defaults to a folder beside the database.
    attachments_path: Path | None = None
    # Show images that notes link to on other sites: this server fetches them (never the browser or
    # the phone) with a strict guard; off turns them back into plain links.
    remote_images: bool = True
    # Let outbound webhooks and automation channels reach a LAN or loopback address (a self-hosted
    # n8n). It turns the address check off altogether, reserved and cloud-metadata addresses
    # included, so it is off by default: one could be pointed at a service that only this
    # computer can reach.
    webhooks_allow_private: bool = False
    # Where the data lives: sqlite:///<file> or postgresql://user:password@host/db. Unset: the
    # SQLite file at sqlite_path.
    database_url: SecretStr | None = None
    # Most connections a Postgres database is opened with (one writer, the rest readers).
    database_pool_max: int = 5
    # Seconds a Postgres server starting while another holds the database waits for it to hand
    # over, for hosts that start the new instance before stopping the old (Render). Both servers
    # must set it; 0 refuses at once, the guard against two servers on one database.
    database_handoff_wait_s: int = 0
    display_timezone: str = Field(default_factory=_default_timezone)
    # IANA zone that decides the server's calendar day: today, overdue, due today, week starts,
    # per-day counts and what a plain date such as 2026-11-20 means. Timestamps stay UTC.
    # Unset: this computer's own zone; UTC (with a warning) only when that cannot be found.
    timezone: str = "UTC"
    _timezone_source: Literal["setting", "detected", "fallback"] = PrivateAttr(default="setting")
    _database: DatabaseUrl = PrivateAttr()
    web_host: str = "127.0.0.1"
    web_port: int = 8765
    # Who can reach this server, as chosen in Setup or Settings, Network: "local" (this computer),
    # "home" (the local network) or "internet" (through public_url, via a tunnel or own domain).
    access_mode: Literal["local", "home", "internet"] = "local"
    public_url: str | None = None
    internet_via: Literal["domain", "tunnel"] | None = None
    # Loopback port where every caller counts as remote; Caddy or a tunnel connects to it.
    public_port: int = 8766
    # Own domain with Caddy's own certificate authority instead of Let's Encrypt (testing, or a
    # private network whose devices trust that authority).
    caddy_internal_ca: bool = False
    # Hour (0-23, local time) a headless server installs a downloaded update.
    update_hour: int = Field(default=4, ge=0, le=23)
    # Secure flag on the sign-in cookie: "auto" sets it when the browser used https (directly or
    # through a trusted proxy); "on" / "off" force it.
    cookie_secure: Literal["auto", "on", "off"] = "auto"
    # Per-run bounds for provider syncs. A run that reaches either limit stops cleanly, reports
    # "partial", and the next run resumes from its checkpoint.
    sync_max_items_per_run: int = 5000
    sync_deadline_secs: int = 120
    # With a central server, stdio sessions should not each run their own background sync.
    stdio_background_sync: bool = True
    # How many MCP tools to publish: "full" (all), "core" (18 daily-driver tools) or "search"
    # (three discovery tools). Smaller sets cost agents far less context per session.
    mcp_toolset: Literal["full", "core", "search"] = "full"
    # Whether "core" also publishes the seven tools agents message each other with.
    mcp_core_messaging: bool = False
    # The most characters one record read may return; a larger one comes back empty with a hint
    # naming the filter or limit to add.
    records_max_response_chars: int = 20_000
    # How long a rejected record write stays in the failure log before it ages out.
    records_failure_retention_days: int = 30
    # The API key a stdio session acts as (its prefix, scope and kind); without one a stdio
    # session is a write-scope agent with its own per-process prefix.
    api_key: SecretStr | None = None
    # Who is trusted (security/trust.py builds its TrustPolicy from these, once per app). They are
    # settings, so .env and config.toml set them as the environment does.
    # Demand a key even from this computer; a loopback caller otherwise needs none.
    require_auth: bool = False
    # Proxy peers whose X-Forwarded-For is believed: comma-separated addresses.
    trusted_proxies: str = ""
    # Believe X-Forwarded-For from a loopback peer (a proxy on this same machine).
    trust_proxy_headers: bool = False
    # Listen beyond loopback with no API key minted: the explicit open-API escape hatch.
    allow_unauthenticated_api: bool = False
    # Turn the API-key gate off: the escape hatch when every key is lost.
    disable_gating: bool = False
    # Host names besides this machine's that browsers may reach the server by: comma-separated.
    allowed_hosts: str = ""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"
    # Development aid: log the stack of any call that holds the event loop for over 100 ms.
    event_loop_watchdog: bool = False
    github_token: SecretStr | None = None
    github_request_timeout: float = 30.0
    todoist_token: SecretStr | None = None
    todoist_request_timeout: float = 30.0
    azure_org: str | None = None
    azure_project: str | None = None
    azure_token: SecretStr | None = None
    azure_request_timeout: float = 30.0
    notion_token: SecretStr | None = None
    notion_database_id: str | None = None
    notion_request_timeout: float = 30.0
    dropbox_app_key: str | None = None
    dropbox_app_secret: SecretStr | None = None
    dropbox_refresh_token: SecretStr | None = None
    dropbox_path: str = "/notesmcp.json"
    s3_bucket: str | None = None
    s3_key: str = "notesmcp.json"
    s3_region: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_session_token: SecretStr | None = None
    gdrive_client_id: str | None = None
    gdrive_client_secret: SecretStr | None = None
    gdrive_refresh_token: SecretStr | None = None
    gdrive_file_id: str | None = None
    blob_request_timeout: float = 30.0

    dashboard_stale_secs: int = 600
    dashboard_stale_task_days: int = 14

    # Sync hooks on or off by name ([hooks] in config.toml); built-ins are on, others off.
    hooks: dict[str, bool] = Field(default_factory=dict)
    # env: NOTESMCP_HOOKS_DISABLED — comma-separated hook names; wins over ``hooks``.
    hooks_disabled: str | None = None

    # Multi-source aggregator
    # Comma list of the enabled sources; unset: every registered source, unconfigured ones as cards.
    sources: str | None = None
    github_login: str | None = None
    # env: NOTESMCP_GITHUB_OWNERS — comma-separated `owner` or `owner/repo`
    # values; each `owner` expands via /users/{owner}/repos. Required when
    # sources includes 'github' via the multi-source aggregator.
    github_owners: str | None = None
    notion_user_id: str | None = None
    # Relation properties that carry hierarchy and dependencies. When unset the
    # conventional Notion names ("Parent item", "Blocked by", "Blocking") are used
    # if the database has them; when set the property must exist.
    notion_parent_property: str | None = None
    notion_blocked_by_property: str | None = None
    notion_blocking_property: str | None = None
    azure_upn: str | None = None
    todoist_user_id: str | None = None

    # Overrides of a provider's SyncPolicy, which holds the defaults; unset means the policy.
    github_stale_secs: int | None = None
    notion_stale_secs: int | None = None
    azure_stale_secs: int | None = None
    todoist_stale_secs: int | None = None
    blob_stale_secs: int | None = None
    local_stale_secs: int | None = None

    github_ratelimit_floor: int | None = None
    notion_ratelimit_floor: int | None = None
    azure_ratelimit_floor: int | None = None
    todoist_ratelimit_floor: int | None = None

    def stale_secs(self, source: str) -> int:
        """Staleness budget: ``<source>_stale_secs`` or ``<family>_stale_secs``, else the policy."""
        return self._sync_override(source, "stale_secs", lookup.get(source).sync.stale_secs)

    def hook_enabled(self, name: str, *, default: bool) -> bool:
        """Whether the sync hook ``name`` runs: switched off, set in ``hooks``, else ``default``."""
        disabled = {n.strip() for n in (self.hooks_disabled or "").split(",") if n.strip()}
        if name in disabled:
            return False
        return self.hooks.get(name, default)

    def ratelimit_floor(self, source: str) -> int:
        """Requests kept in reserve: ``<source>_`` or ``<family>_ratelimit_floor``, else policy."""
        return self._sync_override(
            source, "ratelimit_floor", lookup.get(source).sync.ratelimit_floor
        )

    def _sync_override(self, source: str, setting: str, policy: int) -> int:
        """The first set flat field of ``<source>_<setting>`` and ``<family>_<setting>``."""
        for prefix in dict.fromkeys((source, lookup.family(source))):
            value = getattr(self, f"{prefix}_{setting}", None)
            if value is not None:
                return int(value)
        return policy

    def provider(self, name: str) -> ProviderSettings:
        """A read-only view of a provider's settings; the flat fields stay the storage."""
        spec = lookup.get(name)
        family = lookup.family(name)
        fields = type(self).model_fields
        credentials = {
            f.key: self.configured_credential(f.env_var) for f in spec.credentials.fields
        }
        # A provider added after the flat fields has none: it gets the values they default to.
        timeout_field = f"{family}_request_timeout"
        return ProviderSettings(
            name=name,
            request_timeout=float(getattr(self, timeout_field))
            if timeout_field in fields
            else DEFAULT_REQUEST_TIMEOUT,
            stale_secs=self.stale_secs(name),
            ratelimit_floor=self.ratelimit_floor(name),
            sync_max_items_per_run=self.sync_max_items_per_run,
            sync_deadline_secs=float(self.sync_deadline_secs),
            credentials=MappingProxyType(credentials),
            own=self._own_settings(name, spec.load_settings),
        )

    def _own_settings(
        self, name: str, load: Callable[[], type[BaseModel]] | None
    ) -> BaseModel | None:
        """The spec's own settings: a built-in's flat ``<name>_<field>``, else its env var."""
        if load is None:
            return None
        model = load()
        fields = type(self).model_fields
        values: dict[str, Any] = {}
        for key in model.model_fields:
            flat = f"{name}_{key}"
            if flat in fields:
                values[key] = getattr(self, flat)
            elif (env := os.environ.get(f"NOTESMCP_{flat}".upper())) is not None:
                values[key] = env
        try:
            own: BaseModel = model.model_validate(values)
        except ValidationError as e:
            raise ConfigError(f"{name} settings are not valid: {e}") from e
        return own

    background_sync_interval_secs: int = 30
    # Archived local items older than this many days are deleted for good; 0 keeps them forever.
    archive_retention_days: int = 90
    # How long a create's idempotency_key keeps returning the first result; offline clients
    # replay queued creates, so this must outlast their longest time without a connection.
    idempotency_ttl_days: int = 30

    # An upgrade that changes the database schema first copies the database aside; this many of
    # the newest copies are kept and older ones are deleted.
    migration_backups_keep: int = 3

    @field_validator(
        "require_auth",
        "trust_proxy_headers",
        "allow_unauthenticated_api",
        "disable_gating",
        mode="before",
    )
    @classmethod
    def _switch_text(cls, value: object) -> object:
        """A switch's text as an environment or .env gives it: stray spaces are dropped and a
        blank value is off, as before these were settings; other text still stops startup."""
        if isinstance(value, str):
            return value.strip() or False
        return value

    @field_validator("web_port", "public_port")
    @classmethod
    def _port_in_range(cls, v: int) -> int:
        if not 1 <= v <= 65535:
            raise ValueError(f"a port must be 1..65535, got {v}")
        return v

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, v: str) -> str:
        # ConfigError is not a ValueError, so pydantic lets it through unwrapped.
        return load_zone(v).key

    @field_validator("display_timezone")
    @classmethod
    def _known_display_timezone(cls, v: str) -> str:
        return load_zone(v, "NOTESMCP_DISPLAY_TIMEZONE").key

    @field_validator("idempotency_ttl_days")
    @classmethod
    def _idempotency_ttl_in_range(cls, v: int) -> int:
        if not 1 <= v <= 365:
            raise ValueError(f"idempotency_ttl_days must be 1..365, got {v}")
        return v

    @field_validator("database_pool_max")
    @classmethod
    def _database_pool_max_in_range(cls, v: int) -> int:
        if not 1 <= v <= 50:
            raise ConfigError(f"database_pool_max must be 1..50, got {v}")
        return v

    @field_validator("database_handoff_wait_s")
    @classmethod
    def _database_handoff_wait_s_in_range(cls, v: int) -> int:
        if not 0 <= v <= 600:
            raise ConfigError(f"database_handoff_wait_s must be 0..600, got {v}")
        return v

    @field_validator("migration_backups_keep")
    @classmethod
    def _migration_backups_keep_in_range(cls, v: int) -> int:
        if not 1 <= v <= 50:
            raise ValueError(f"migration_backups_keep must be 1..50, got {v}")
        return v

    @model_validator(mode="after")
    def _server_timezone_from_this_computer(self) -> Settings:
        if "timezone" in self.model_fields_set:
            self._timezone_source = "setting"
            return self
        detected = detect_local_zone()
        if detected is None:
            self.timezone = "UTC"
            self._timezone_source = "fallback"
        else:
            self.timezone = detected
            self._timezone_source = "detected"
        return self

    @property
    def timezone_source(self) -> Literal["setting", "detected", "fallback"]:
        """Where ``timezone`` came from: NOTESMCP_TIMEZONE, this computer, or the UTC fallback."""
        return self._timezone_source

    def log_timezone(self) -> None:
        """Say once, at startup, which zone decides the calendar day and why."""
        if self._timezone_source == "fallback":
            logger.warning(
                "server_timezone: NOTESMCP_TIMEZONE is not set and this computer's time zone "
                "could not be found; using UTC. Set NOTESMCP_TIMEZONE to choose the zone."
            )
        else:
            logger.info(
                "server_timezone: %s (%s)",
                self.timezone,
                "from NOTESMCP_TIMEZONE" if self._timezone_source == "setting" else "this computer",
            )

    def log_config_files(self) -> None:
        """Say once, at startup, which config.toml and .env were read (paths only, never values)."""
        toml = config_toml_path()
        env_file = Path(str(self.model_config.get("env_file") or ".env")).resolve()
        logger.info(
            "config_files: config.toml: %s, .env: %s",
            toml if toml.is_file() else f"none (looked for {toml})",
            env_file if env_file.is_file() else f"none (looked for {env_file})",
        )
        dotenv_names = (
            DotEnvSettingsSource(type(self), env_file=env_file).env_vars.keys()
            if env_file.is_file()
            else ()
        )
        unknown = unknown_env_vars([*os.environ, *dotenv_names], type(self).model_fields)
        if unknown:
            # Names only: a value may be a secret.
            logger.warning("Ignored, no setting has these names: %s", ", ".join(unknown))

    @model_validator(mode="after")
    def _display_follows_server_timezone(self) -> Settings:
        # Dates are shown in the zone that decides the calendar day unless a display zone is set
        # (set, or detected from this computer: both are the server's day).
        if "display_timezone" not in self.model_fields_set:
            self.display_timezone = self.timezone
        return self

    @model_validator(mode="after")
    def _database_url_names_the_database(self) -> Settings:
        raw = reveal(self.database_url)
        if not raw:
            self._database = DatabaseUrl(backend=Backend.SQLITE, path=self.sqlite_path)
            return self
        url = parse_database_url(raw)
        if url.backend is Backend.SQLITE and url.path is not None:
            named = "sqlite_path" in self.model_fields_set
            if named and url.path.resolve() != self.sqlite_path.resolve():
                raise ConfigError(
                    f"NOTESMCP_DATABASE_URL names {url.path} but NOTESMCP_SQLITE_PATH names "
                    f"{self.sqlite_path}; set one of them"
                )
            # Backups, attachments and the doctor follow the file in use.
            self.sqlite_path = url.path
        self._database = url
        return self

    def database(self) -> DatabaseUrl:
        """The database the server opens: NOTESMCP_DATABASE_URL, else the file at sqlite_path."""
        return self._database

    @property
    def agent_state_root(self) -> Path:
        """Where each managed agent keeps its per-conversation files, beside the database."""
        return self.sqlite_path.parent / "agents"

    @model_validator(mode="after")
    def _attachments_beside_database(self) -> Settings:
        if self.attachments_path is None:
            self.attachments_path = self.sqlite_path.parent / "attachments"
        return self
