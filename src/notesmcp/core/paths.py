"""The JSON API's prefix and the API URLs services hand out, defined once for every layer."""

from __future__ import annotations

from typing import Final
from urllib.parse import quote

API_PREFIX: Final[str] = "/api/v1"


def attachment_file_url(attachment_id: str) -> str:
    """Where an attachment's bytes are served."""
    return f"{API_PREFIX}/attachments/{attachment_id}/file"


def media_proxy_url(source: str) -> str:
    """The guarded proxy address for a picture on another site."""
    return f"{API_PREFIX}/media?url=" + quote(source, safe="")


__all__ = ["API_PREFIX", "attachment_file_url", "media_proxy_url"]
