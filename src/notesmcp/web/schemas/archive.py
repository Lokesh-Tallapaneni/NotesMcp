"""The archive: purging archived items for good."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel


class PurgeResponse(WireModel):
    """Archived items deleted for good, and each one skipped with its reason."""

    deleted: list[str]
    skipped: list[dict[str, str]]
