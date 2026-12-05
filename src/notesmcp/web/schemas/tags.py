"""Tags."""

from __future__ import annotations

from pydantic import BaseModel


class TagManageResponse(BaseModel):
    action: str
    name: str
    new_name: str | None = None
    # False when nothing changed (a rename that only changes case: names are stored lowercase).
    changed: bool = True


class TagCountResponse(BaseModel):
    id: str
    name: str
    item_count: int


class TagsListResponse(BaseModel):
    tags: list[TagCountResponse]
    truncated: bool
    total: int | None = None
    next_offset: int | None = None
