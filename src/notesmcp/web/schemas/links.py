"""Links between items."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel


class LinkedItemResponse(WireModel):
    """One row of the links listing; the other item's title and source are null when it is gone."""

    item_id: str
    link_type: str
    created_at: str
    item_title: str | None
    item_source: str | None


class LinksListResponse(WireModel):
    outgoing: list[LinkedItemResponse]
    incoming: list[LinkedItemResponse]
    truncated: dict[str, bool]
    totals: dict[str, int] | None = None
    next_offsets: dict[str, int] | None = None


class LinkOkResponse(WireModel):
    """link_items success payload."""

    ok: bool
    from_item_id: str
    to_item_id: str
    link_type: str


class UnlinkResponse(WireModel):
    """unlink_items success payload — ``removed=False`` means the edge was absent."""

    ok: bool
    removed: bool
