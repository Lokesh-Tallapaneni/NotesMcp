"""Files attached to items."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class AttachmentResponse(WireModel):
    """A file attached to an item, with the URL it is served from."""

    id: str
    item_id: str
    file_name: str
    mime_type: str
    size_bytes: int
    source: str | None
    upstream_url: str | None
    added_by: str | None
    created_at: str
    inline: bool
    url: str


class AttachmentsListResponse(PageFields):
    items: list[AttachmentResponse]
