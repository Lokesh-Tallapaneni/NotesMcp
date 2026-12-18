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
    item_is_task: bool | None = None
    item_done: bool | None = None


class LinksListResponse(PageFields):
    """Outgoing links first, then incoming; each row says which way it points."""

    items: list[LinkedItemResponse]


class LinkResponse(WireModel):
    """One typed link from an item or a record (the other is null) to an item."""

    from_item_id: str | None
    from_record_id: str | None
    to_item_id: str
    link_type: str


class DependencyResponse(WireModel):
    """One dependency: ``blocker_id`` must be done before ``blocked_id``."""

    blocker_id: str
    blocked_id: str
