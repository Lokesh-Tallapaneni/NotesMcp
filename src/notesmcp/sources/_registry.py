"""Static source-provider registry — one dict, no decorator plumbing.

Each source class self-registers by being listed here. Replaces the
``@source_provider`` decorator + ``discover_all`` walker that used to
populate the registry indirectly. Explicit is better than implicit — a
newly-added source needs to be added here, which is a one-line diff you
can see in review.

Consumers:
- ``notesmcp.aggregator.registry.build_sources`` — looks a name up by
  ``get_source`` to build the ``sources`` dict passed to
  ``AggregatorService``.
- ``notesmcp.config`` — iterates ``all_sources`` to validate credential
  fields declared by each source's ``CREDENTIAL_SCHEMA``.
- ``notesmcp.credentials.trial`` — uses ``get_source`` to trial-build a
  transient source from user-submitted credentials.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from notesmcp.core.models import SourceName
from notesmcp.sources.azure import AzureSource
from notesmcp.sources.blob import DropboxSource, GDriveSource, S3Source
from notesmcp.sources.github import GitHubSource
from notesmcp.sources.local import LocalSource
from notesmcp.sources.notion import NotionSource
from notesmcp.sources.todoist import TodoistSource


@dataclass(frozen=True, slots=True)
class SourceProviderEntry:
    """One row in the static source registry."""

    name: str
    cls: type[Any]
    title: str


_SOURCES: dict[str, SourceProviderEntry] = {
    SourceName.LOCAL.value: SourceProviderEntry(
        name=SourceName.LOCAL.value, cls=LocalSource, title="Local"
    ),
    SourceName.GITHUB.value: SourceProviderEntry(
        name=SourceName.GITHUB.value, cls=GitHubSource, title="GitHub"
    ),
    SourceName.NOTION.value: SourceProviderEntry(
        name=SourceName.NOTION.value, cls=NotionSource, title="Notion"
    ),
    SourceName.AZURE.value: SourceProviderEntry(
        name=SourceName.AZURE.value, cls=AzureSource, title="Azure DevOps"
    ),
    SourceName.TODOIST.value: SourceProviderEntry(
        name=SourceName.TODOIST.value, cls=TodoistSource, title="Todoist"
    ),
    SourceName.DROPBOX.value: SourceProviderEntry(
        name=SourceName.DROPBOX.value, cls=DropboxSource, title="Dropbox"
    ),
    SourceName.S3.value: SourceProviderEntry(
        name=SourceName.S3.value, cls=S3Source, title="Amazon S3"
    ),
    SourceName.GDRIVE.value: SourceProviderEntry(
        name=SourceName.GDRIVE.value, cls=GDriveSource, title="Google Drive"
    ),
}


def all_sources() -> tuple[SourceProviderEntry, ...]:
    """Every registered source in registration order."""
    return tuple(_SOURCES.values())


def get_source(name: str) -> SourceProviderEntry | None:
    """Look up a source entry by name; None if unknown."""
    return _SOURCES.get(name)


__all__ = ["SourceProviderEntry", "all_sources", "get_source"]
