"""Navigation: sidebar counts, the release note and the command palette."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel, omit_none


class NavSourceResponse(WireModel):
    name: str
    state: str
    last_sync_age_secs: int | None
    is_remote: bool
    # From the provider catalog, so a client names the source without its own table.
    title: str
    short_code: str
    hide_ref: bool


class NavProjectResponse(WireModel):
    id: str
    # Named by path, parent then child.
    name: str
    # Starred by the person (the list is the starred ones); false for the busiest-projects list.
    starred: bool


class NavCountsResponse(WireModel):
    """Sidebar badges and the per-source status list."""

    review: int
    unsorted: int
    tasks: int
    notes: int
    today: int
    # Agents' messages waiting for your approval.
    agents: int
    sources: list[NavSourceResponse]
    sources_attention: int
    timezone: str
    timezone_source: str
    # Active projects whose items changed last, at most eight, for the sidebar.
    projects: list[NavProjectResponse]
    # Of review, agents and records: the pages with something in them.
    pages_in_use: list[str]


class NavAboutResponse(WireModel):
    """The newest release heading and its bullet lines (empty when there is no note)."""

    release: str
    notes: list[str]


class PaletteEntryResponse(WireModel):
    """One line of the command palette."""

    kind: str
    label: str
    sub: str
    href: str
    id: str | None = omit_none()
    action: str | None = omit_none()
    group: str | None = omit_none()


class PaletteResponse(WireModel):
    items: list[PaletteEntryResponse]
