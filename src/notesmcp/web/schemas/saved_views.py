"""Saved views of the Tasks page."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class SavedViewResponse(WireModel):
    id: str
    name: str
    # The filters and grouping the view restores; the keys belong to the Tasks page.
    state: dict[str, Any]


class SavedViewsResponse(PageFields):
    items: list[SavedViewResponse]
