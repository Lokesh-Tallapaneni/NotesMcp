"""Links between items."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class LinkedItemResponse(BaseModel):
    """One row inside outgoing/incoming of the links listing."""

    item_id: str
    link_type: str
    created_at: str
    item_title: str
    item_source: str

    model_config = ConfigDict(extra="allow")


class LinksListResponse(BaseModel):
    outgoing: list[LinkedItemResponse]
    incoming: list[LinkedItemResponse]
    truncated: dict[str, bool]
    totals: dict[str, int] | None = None
    next_offsets: dict[str, int] | None = None


class LinkOkResponse(BaseModel):
    """link_items success payload."""

    ok: bool
    from_item_id: str
    to_item_id: str
    link_type: str


class UnlinkResponse(BaseModel):
    """unlink_items success payload — ``removed=False`` means the edge was absent."""

    ok: bool
    removed: bool
