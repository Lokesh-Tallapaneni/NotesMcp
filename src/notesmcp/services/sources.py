"""Source status for the header icon, the health check and remote attachment fetching."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar, Protocol, cast

from notesmcp.aggregator import AggregatorService
from notesmcp.config import Settings
from notesmcp.core.errors import (
    CredentialValidationError,
    NotesMCPError,
    ValidationError,
)
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.contract import HealthCheck
from notesmcp.registry import Capability, SourceKind, lookup
from notesmcp.services import api_keys as key_service
from notesmcp.services.attachments import sniff_image_type
from notesmcp.services.guards import UnknownSourceError

logger = logging.getLogger(__name__)


class InvalidAttachmentId(NotesMCPError):
    """The attachment id is not one the provider issues."""

    code: ClassVar[str] = "invalid_attachment_id"
    status: ClassVar[int] = 400


class AttachmentsUnsupported(NotesMCPError):
    """The provider has no attachments to fetch."""

    code: ClassVar[str] = "attachments_unsupported"
    status: ClassVar[int] = 501


class AttachmentSourceUnconfigured(NotesMCPError):
    """The provider whose attachment was asked for is not configured."""

    code: ClassVar[str] = "source_not_configured"
    status: ClassVar[int] = 409


class AttachmentFetchFailed(NotesMCPError):
    """The provider refused or failed the attachment download."""

    code: ClassVar[str] = "attachment_fetch_failed"
    status: ClassVar[int] = 502


@dataclass(frozen=True, slots=True)
class HealthReport:
    """Database and per-source health."""

    status: str
    database: str
    sources: dict[str, str]
    not_configured: list[str]


def require_known_source(agg: AggregatorService, name: str) -> None:
    """An unknown name is ``unknown_source`` (404); a provider that is not set up is a 409."""
    if not lookup.is_registered(name):
        raise UnknownSourceError(f"no source called {name!r}")
    agg.require_source(name)


async def instance_id(agg: AggregatorService) -> str:
    """This server's stable random id (kept in ``app_settings``)."""
    from notesmcp.security.settings_store import AppSettingsStore

    return await AppSettingsStore(cache=agg.cache).instance_id()


async def database_state(agg: AggregatorService) -> str:
    """``"ok"`` once the database answers; an unreachable one raises."""
    await agg.cache.verify_connection()
    return "ok"


async def health_report(agg: AggregatorService) -> HealthReport:
    """Probe the database and summarise each remote source's state."""
    await database_state(agg)
    states: dict[str, str] = dict(agg.source_health())
    bad = any(s in {"failing", "stale"} for s in states.values())
    return HealthReport(
        status="degraded" if bad else "ready",
        database="ok",
        sources=states,
        not_configured=sorted(n for n, s in states.items() if s == "not_configured"),
    )


@dataclass(frozen=True, slots=True)
class DisconnectResult:
    """What disconnecting a source removed and what still configures it."""

    removed_fields: list[str]
    env_fields: list[str]
    items_purged: int
    items_kept: int


def env_overrides(schema: CredentialSchema, settings: Settings) -> list[str]:
    """Fields set in the environment, ``.env`` or ``config.toml``: they win over a saved value."""
    return [f.key for f in schema.fields if settings.configured_credential(f.env_var)]


def credential_schema_for(name: str, source: object) -> CredentialSchema | None:
    """The credential schema of a registered source, from its class or else its registry spec.

    A configured blob source is a plain ``BlobSource`` (one class serves every store), so its
    schema comes from the provider's registry entry.
    """
    instance_schema = getattr(source, "CREDENTIAL_SCHEMA", None)
    if isinstance(instance_schema, CredentialSchema):
        return instance_schema
    return lookup.get(name).credentials if lookup.is_registered(name) else None


def source_kind(name: str) -> SourceKind:
    """A service you sign in to, or a file NotesMCP reads; an unregistered source is a service."""
    return lookup.get(name).kind if lookup.is_registered(name) else SourceKind.SERVICE


@dataclass(frozen=True, slots=True)
class SavedCredentials:
    """The outcome of a credential save that the provider accepted."""

    health: HealthCheck
    cleared: list[str]
    env_overrides: list[str]


def _submitted_fields(schema: CredentialSchema, raw: Mapping[str, object]) -> dict[str, str | None]:
    """The schema's fields from a form or body, trimmed; a blank or missing one is None."""
    unknown = sorted(set(raw) - {f.key for f in schema.fields})
    if unknown:
        raise ValidationError(
            field="values", reason=f"{schema.title} has no field {', '.join(map(repr, unknown))}"
        )
    submitted: dict[str, str | None] = {}
    for f in schema.fields:
        value = raw.get(f.key)
        if value is not None and not isinstance(value, str):
            raise ValidationError(field=f.key, reason="must be text")
        submitted[f.key] = (value or "").strip() or None
    return submitted


async def save_credentials(
    agg: AggregatorService,
    schema: CredentialSchema,
    raw: Mapping[str, object],
    *,
    to_clear: frozenset[str] = frozenset(),
) -> SavedCredentials:
    """Test the credentials against the provider, store them and rebuild the source.

    A blank or missing value keeps the stored one; fields in ``to_clear`` are removed. Every field
    is written in one transaction, so a failed save changes nothing. The provider's own error
    text is logged by class only and never returned, as it can carry tokens or URLs.
    """
    name = schema.source
    submitted = _submitted_fields(schema, raw)
    store = agg.credential_store
    stored = await store.readable_for(name)
    merged = {
        f.key: None if f.key in to_clear else submitted.get(f.key) or stored.get(f.key)
        for f in schema.fields
    }
    try:
        schema.validate_required(merged)
        schema.validate_values(merged)
    except CredentialValidationError as exc:
        raise ValidationError(field=exc.field, reason=str(exc)) from None
    try:
        health = await key_service.trial_check(agg, name, merged)
    except Exception as exc:
        logger.warning(
            "settings_trial_failed", extra={"source": name, "exc_class": type(exc).__name__}
        )
        raise ValidationError(
            field="credentials",
            reason=f"The provider could not be checked ({type(exc).__name__}). Try again.",
        ) from exc
    if not health.healthy:
        raise ValidationError(
            field="credentials",
            reason=(
                f"The provider did not accept these credentials ({health.exc_class}). "
                "Check them and try again."
            ),
        )
    async with agg.cache.transaction():
        for key, value in submitted.items():
            if value is not None:
                await store.set(name, key, value)
        for key in to_clear:
            await store.delete(name, key)
    await agg.rebuild_source(name)
    agg.source_changed(name, connected=True)
    overrides = env_overrides(schema, agg.settings)
    if overrides:
        logger.warning("settings_env_overrides_saved", extra={"source": name, "fields": overrides})
    return SavedCredentials(health=health, cleared=sorted(to_clear), env_overrides=overrides)


async def disconnect_source(
    agg: AggregatorService, schema: CredentialSchema, *, purge_items: bool = False
) -> DisconnectResult:
    """Forget a source's stored credentials and stop syncing it.

    Cached items are kept by default: they stay readable and the source shows as not configured
    until it is connected again. ``purge_items`` deletes them and their attachment files instead.
    Fields set through environment variables cannot be removed here and keep the source configured.
    """
    name = schema.source
    removed = await agg.credential_store.delete_all(name)
    await agg.rebuild_source(name)
    purged: list[str] = []
    if purge_items:
        purged, files = await agg.cache.remove_source_items(name)
        await agg.cache.dismiss_changes_for_items(purged)
        await agg.cache.delete_attachment_files(files)
    agg.source_changed(name, connected=False)
    kept = await agg.cache.count_items(source=name)
    env = env_overrides(schema, agg.settings)
    logger.info(
        "source_disconnected",
        extra={"source": name, "purged": len(purged), "kept": kept, "env_fields": env},
    )
    return DisconnectResult(
        removed_fields=removed, env_fields=env, items_purged=len(purged), items_kept=kept
    )


class AttachmentFetcher(Protocol):
    """A configured provider that declares ``Capability.FETCH_ATTACHMENT``."""

    async def fetch_attachment(self, attachment_id: str) -> tuple[bytes, str]: ...


class AttachmentIdChecker(Protocol):
    """The provider class's check of an attachment id (a reason when it is not one)."""

    @staticmethod
    def check_attachment_id(attachment_id: str) -> str | None: ...


async def fetch_attachment(
    agg: AggregatorService, name: str, attachment_id: str
) -> tuple[bytes, str]:
    """Download a provider's attachment with its stored credentials and decide the content type.

    Providers often label downloads ``application/octet-stream``, which browsers will not render
    in ``<img>``, so well-known image magic bytes are sniffed. SVG is deliberately not sniffed:
    same-origin SVG with inline script is an XSS vector for anyone who can write a remote item.
    """
    agg.require_source(name)
    if not lookup.has_capability(name, Capability.FETCH_ATTACHMENT):
        raise AttachmentsUnsupported(f"{name} has no attachments to fetch")
    checker = cast(AttachmentIdChecker, lookup.load_source_class(name))
    reason = checker.check_attachment_id(attachment_id)
    if reason is not None:
        raise InvalidAttachmentId(reason)
    if not agg.is_configured(name):
        raise AttachmentSourceUnconfigured(f"{name} source not configured")
    source = cast(AttachmentFetcher, agg.get_source(name))
    try:
        content, _ = await source.fetch_attachment(attachment_id)
    except Exception as exc:
        logger.exception("attachment_fetch_failed", extra={"source": name})
        raise AttachmentFetchFailed("upstream fetch failed") from exc
    return content, sniff_image_type(content) or "application/octet-stream"
