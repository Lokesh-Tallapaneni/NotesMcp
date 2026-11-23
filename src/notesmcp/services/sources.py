"""Source status for the header icon, the health check and Azure attachment fetching."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.services.attachments import sniff_image_type
from notesmcp.services.dates import format_relative_time

logger = logging.getLogger(__name__)

_AZURE_ATTACHMENT_ID = re.compile(
    r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}"
)


class InvalidAttachmentId(ValueError):
    """The attachment id is not a UUID."""


class AzureUnconfigured(RuntimeError):
    """The Azure source is not configured."""


class AttachmentFetchFailed(RuntimeError):
    """Azure refused or failed the attachment download."""


@dataclass(frozen=True, slots=True)
class BackendStatus:
    """The header-icon state."""

    state: str
    label: str
    detail: str
    last_sync_age: str | None


@dataclass(frozen=True, slots=True)
class HealthReport:
    """Database and per-source health."""

    status: str
    database: str
    sources: dict[str, str]
    not_configured: list[str]


def source_state(health: str) -> str:
    """Map a source card's health light to the state word the UI and API use."""
    return {"red": "failing", "amber": "stale"}.get(health, "ok")


def _age_label(secs: int | None) -> str | None:
    if secs is None:
        return None
    return format_relative_time(datetime.now(UTC) - timedelta(seconds=secs))


async def backend_status(service: Any) -> BackendStatus:
    """Header-icon state from the source cards alone: no dashboard build, no item queries."""
    if not isinstance(service, AggregatorService):
        return BackendStatus(
            state="local", label="Local · no sync needed", detail="local", last_sync_age=None
        )
    cards = [c for c in await service.list_sources(with_counts=False) if c.is_remote]
    unconfigured = [c for c in cards if c.unconfigured]
    live = [c for c in cards if not c.unconfigured]
    ages = [c.last_sync_age_secs for c in live if c.last_sync_age_secs is not None]
    age = _age_label(min(ages)) if ages else None
    setup = f"{len(unconfigured)} source{'s' if len(unconfigured) != 1 else ''} need setup"
    failing = [c for c in live if c.health == "red"]
    if failing:
        state, label = "error", f"{len(failing)} source{'s' if len(failing) != 1 else ''} failing"
    elif any(c.health == "amber" for c in live):
        state, label = "stale", "Stale · data is old"
    elif live:
        state = "ok"
        label = f"Synced {age} ago" if age else "Synced"
        if unconfigured:
            label += f" · {setup}"
    elif unconfigured:
        state, label = "setup", setup
    else:
        state, label = "local", "Local · no sync needed"
    detail = ", ".join(c.name for c in live) or "local"
    return BackendStatus(state=state, label=label, detail=detail, last_sync_age=age)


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
        if card.unconfigured:
            states[card.name] = "not_configured"
        else:
            states[card.name] = source_state(card.health)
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
        raise InvalidAttachmentId(attachment_id)
    source = agg.get_source("azure")
    if not isinstance(source, AzureSource):
        raise AzureUnconfigured("azure")
    try:
        content, _ = await source.fetch_attachment(attachment_id)
    except Exception as exc:
        logger.exception("azure_attachment_fetch_failed")
        raise AttachmentFetchFailed(attachment_id) from exc
    return content, sniff_image_type(content) or "application/octet-stream"
