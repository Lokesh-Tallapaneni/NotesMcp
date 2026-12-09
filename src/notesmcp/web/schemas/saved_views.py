"""Saved views: the Tasks page's and each record type table's."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class SavedViewResponse(WireModel):
    id: str
    # The page the view belongs to: "tasks" or "record_type:<id>".
    scope: str
    name: str
    # The choices the view restores; the keys belong to its page.
    state: dict[str, Any]
    # What a record type no longer has, left out of state: "sort", "filters[1]", "cols.notes".
    dropped: list[str] = Field(default_factory=list)


class SavedViewsResponse(PageFields):
    items: list[SavedViewResponse]
