"""Tags."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class TagCountResponse(WireModel):
    id: str
    name: str
    item_count: int


class TagsListResponse(PageFields):
    items: list[TagCountResponse]
