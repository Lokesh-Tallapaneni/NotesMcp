"""Tags."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class TagCountResponse(WireModel):
    id: str
    name: str
    item_count: int


class TagChangedResponse(TagCountResponse):
    change_id: int | None


class TagDeletedResponse(WireModel):
    change_id: int


class TagsListResponse(PageFields):
    items: list[TagCountResponse]
