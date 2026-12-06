"""Tags."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class TagManageResponse(WireModel):
    action: str
    name: str
    new_name: str | None = None
    # False when nothing changed (a rename that only changes case: names are stored lowercase).
    changed: bool = True


class TagCountResponse(WireModel):
    id: str
    name: str
    item_count: int


class TagsListResponse(PageFields):
    items: list[TagCountResponse]
