"""Links between items."""

from __future__ import annotations

from typing import Literal

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class LinkedItemResponse(WireModel):
    """One row of the links listing; the other item's title and source are null when it is gone."""

    direction: Literal["outgoing", "incoming"]
    item_id: str
    link_type: str
    created_at: str
    item_title: str | None
    item_source: str | None


class LinksListResponse(PageFields):
    """Outgoing links first, then incoming; each row says which way it points."""

    items: list[LinkedItemResponse]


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
