"""Files attached to a synced item, read from the payload the last sync already stored."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, cast

from notesmcp.registry import Capability, lookup

MAX_ATTACHMENTS = 50


class AttachmentExtractor(Protocol):
    """A provider class that declares ``Capability.ATTACHMENTS``."""

    @staticmethod
    def extract_attachments(payload: Mapping[str, Any]) -> list[dict[str, Any]]: ...


def remote_attachments(source: str, payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Name, size and a link for each file the source says is attached; others have none.

    Each provider with ``Capability.ATTACHMENTS`` reads its own payload (Azure attached files,
    Notion file properties); the list is capped at ``MAX_ATTACHMENTS``.
    """
    if not lookup.is_registered(source) or Capability.ATTACHMENTS not in lookup.capabilities(
        source
    ):
        return []
    extractor = cast(AttachmentExtractor, lookup.load_source_class(source))
    return extractor.extract_attachments(payload)[:MAX_ATTACHMENTS]


__all__ = ["MAX_ATTACHMENTS", "AttachmentExtractor", "remote_attachments"]
