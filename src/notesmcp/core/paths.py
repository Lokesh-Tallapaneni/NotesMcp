"""The JSON API's prefix and the API URLs services hand out, defined once for every layer."""

from __future__ import annotations

from typing import Final
from urllib.parse import quote

API_PREFIX: Final[str] = "/api/v1"
# Page read models: only the web pages and the Android app read them; they are not MCP tools.
UI_PREFIX: Final[str] = "/api/ui"
# Raised on any breaking change under API_PREFIX or UI_PREFIX, so a client sees it is out of step.
API_REVISION: Final[int] = 1
API_REVISION_HEADER: Final[str] = "X-NotesMCP-API-Revision"
# The desktop app's own controls (web/api/desktop.py): outside the API prefix, with their own token.
DESKTOP_PREFIX: Final[str] = "/desktop"


def item_url(item_id: str) -> str:
    """Where one item is read (the ``Location`` of a create)."""
    return f"{API_PREFIX}/items/{quote(item_id, safe='')}"


def project_url(project_id: str) -> str:
    """Where one project is read (the ``Location`` of a create)."""
    return f"{API_PREFIX}/projects/{quote(project_id, safe='')}"


def record_url(record_id: str) -> str:
    """Where one record is read."""
    return f"{API_PREFIX}/records/{quote(record_id, safe='')}"


def attachment_file_url(attachment_id: str) -> str:
    """Where an attachment's bytes are served."""
    return f"{API_PREFIX}/attachments/{attachment_id}/file"


def media_proxy_url(source: str) -> str:
    """The guarded proxy address for a picture on another site."""
    return f"{API_PREFIX}/media?url=" + quote(source, safe="")


__all__ = [
    "API_PREFIX",
    "UI_PREFIX",
    "attachment_file_url",
    "item_url",
    "media_proxy_url",
    "project_url",
    "record_url",
]
