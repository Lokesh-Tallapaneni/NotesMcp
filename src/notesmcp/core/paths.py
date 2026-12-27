"""The JSON API's prefix, the API URLs and the web pages services hand out, defined once."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from urllib.parse import quote, urlencode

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


def agent_group_url(group_id: str) -> str:
    """Where one group of agents is read (the ``Location`` of a create)."""
    return f"{API_PREFIX}/agent-groups/{quote(group_id, safe='')}"


def attachment_file_url(attachment_id: str) -> str:
    """Where an attachment's bytes are served."""
    return f"{API_PREFIX}/attachments/{attachment_id}/file"


def media_proxy_url(source: str) -> str:
    """The guarded proxy address for a picture on another site."""
    return f"{API_PREFIX}/media?url=" + quote(source, safe="")


def item_page_url(item_id: str) -> str:
    """The web page of one item."""
    return f"/item/{quote(item_id, safe='')}"


def project_page_url(project_id: str) -> str:
    """The web page of one project."""
    return f"/projects/{quote(project_id, safe='')}"


def record_page_url(record_id: str) -> str:
    """The web page of one record."""
    return f"/record/{quote(record_id, safe='')}"


def search_page_url(query: str) -> str:
    """The search page showing ``query``."""
    return "/search?" + urlencode({"q": query})


@dataclass(frozen=True, slots=True)
class WebPage:
    """A page the command palette offers; ``phone_tab`` pages may sit on the phone bar."""

    key: str
    label: str
    phone_tab: bool = True

    @property
    def href(self) -> str:
        return f"/{self.key}"


# In the Menu's order, which the phone bar and the palette keep.
PAGES: Final[tuple[WebPage, ...]] = (
    WebPage("today", "Today"),
    WebPage("inbox", "Inbox"),
    WebPage("review", "Review"),
    WebPage("tasks", "Tasks"),
    WebPage("notes", "Notes"),
    WebPage("upcoming", "Upcoming"),
    WebPage("projects", "Projects"),
    WebPage("records", "Records"),
    WebPage("tree", "Tree"),
    WebPage("map", "Map"),
    WebPage("insights", "Insights"),
    WebPage("tags", "Tags"),
    WebPage("activity", "Activity"),
    WebPage("agents", "Agents"),
    WebPage("sources", "Sources"),
    WebPage("archive", "Archive"),
    WebPage("welcome", "Get started", phone_tab=False),
    WebPage("settings", "Settings", phone_tab=False),
)


__all__ = [
    "API_PREFIX",
    "UI_PREFIX",
    "agent_group_url",
    "attachment_file_url",
    "item_url",
    "media_proxy_url",
    "project_url",
    "record_url",
]
