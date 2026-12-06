"""Source status for the header icon, the health check and Azure attachment fetching."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.provider import HEALTH_STATE, HealthCheck
from notesmcp.core.errors import CredentialValidationError, NotesMCPError, ValidationError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.services import api_keys as key_service
from notesmcp.services.attachments import sniff_image_type

logger = logging.getLogger(__name__)

_AZURE_ATTACHMENT_ID = re.compile(
    r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}"
)


class InvalidAttachmentId(NotesMCPError):
    """The attachment id is not a UUID."""

    code: ClassVar[str] = "invalid_attachment_id"
    status: ClassVar[int] = 400


class AzureUnconfigured(NotesMCPError):
    """The Azure source is not configured."""

    code: ClassVar[str] = "azure_unconfigured"
    status: ClassVar[int] = 503


class AttachmentFetchFailed(NotesMCPError):
    """Azure refused or failed the attachment download."""

    code: ClassVar[str] = "attachment_fetch_failed"
    status: ClassVar[int] = 502


@dataclass(frozen=True, slots=True)
class HealthReport:
    """Database and per-source health."""

    status: str
    database: str
    sources: dict[str, str]
    not_configured: list[str]


def source_state(health: str) -> str:
    """Map a source card's health light to the state word the UI and API use."""
    return HEALTH_STATE.get(health, "ok")


async def instance_id(agg: AggregatorService) -> str:
    """This server's stable random id (kept in ``app_settings``)."""
    from notesmcp.security.settings_store import AppSettingsStore

    return await AppSettingsStore(cache=agg.cache).instance_id()


async def health_report(agg: AggregatorService) -> HealthReport:
    """Probe the database and summarise each remote source's state."""
    async with agg.cache.connect() as conn:
        await conn.execute("SELECT 1")
    states: dict[str, str] = {}
    for card in await agg.list_sources(with_counts=False):
        if not card.is_remote:
            continue
        states[card.name] = card.state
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


def env_overrides(schema: CredentialSchema) -> list[str]:
    """Fields whose ``NOTESMCP_*`` variable is set: the server uses it, not the saved value."""
    return [f.key for f in schema.fields if os.environ.get(f.env_var)]


def credential_schema_for(name: str, source: object) -> CredentialSchema | None:
    """The credential schema of a registered source (blob has one per backend)."""
    instance_schema = getattr(source, "CREDENTIAL_SCHEMA", None)
    if isinstance(instance_schema, CredentialSchema):
        return instance_schema
    from notesmcp.sources.blob import (
        DROPBOX_CREDENTIAL_SCHEMA,
        GDRIVE_CREDENTIAL_SCHEMA,
        S3_CREDENTIAL_SCHEMA,
    )

    return {
        "dropbox": DROPBOX_CREDENTIAL_SCHEMA,
        "s3": S3_CREDENTIAL_SCHEMA,
        "gdrive": GDRIVE_CREDENTIAL_SCHEMA,
    }.get(name)


@dataclass(frozen=True, slots=True)
class SavedCredentials:
    """The outcome of a credential save that the provider accepted."""

    health: HealthCheck
    cleared: list[str]
    env_overrides: list[str]


def _submitted_fields(schema: CredentialSchema, raw: Mapping[str, object]) -> dict[str, str | None]:
    """The schema's fields from a form or body, trimmed; a blank or missing one is None."""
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
    overrides = env_overrides(schema)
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
    from notesmcp.sources._helpers import delete_attachment_files

    name = schema.source
    removed = await agg.credential_store.delete_all(name)
    await agg.rebuild_source(name)
    purged: list[str] = []
    if purge_items:
        purged, files = await agg.cache.remove_source_items(name)
        await agg.cache.dismiss_changes_for_items(purged)
        await delete_attachment_files(agg.cache, files)
    kept = await agg.cache.count_items(source=name)
    env = env_overrides(schema)
    logger.info(
        "source_disconnected",
        extra={"source": name, "purged": len(purged), "kept": kept, "env_fields": env},
    )
    return DisconnectResult(
        removed_fields=removed, env_fields=env, items_purged=len(purged), items_kept=kept
    )


async def fetch_azure_attachment(agg: AggregatorService, attachment_id: str) -> tuple[bytes, str]:
    """Download an Azure attachment with the configured PAT and decide its served content type.

    Azure labels most downloads ``application/octet-stream``, which browsers will not render in
    ``<img>``, so well-known image magic bytes are sniffed. SVG is deliberately not sniffed:
    same-origin SVG with inline script is an XSS vector for anyone who can write a work item.
    """
    from notesmcp.sources.azure import AzureSource

    agg.require_source("azure")
    if not _AZURE_ATTACHMENT_ID.fullmatch(attachment_id):
        raise InvalidAttachmentId("expected a UUID")
    source = agg.get_source("azure")
    if not isinstance(source, AzureSource):
        raise AzureUnconfigured("azure source not configured")
    try:
        content, _ = await source.fetch_attachment(attachment_id)
    except Exception as exc:
        logger.exception("azure_attachment_fetch_failed")
        raise AttachmentFetchFailed("upstream fetch failed") from exc
    return content, sniff_image_type(content) or "application/octet-stream"
