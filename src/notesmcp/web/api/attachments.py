"""Item attachments: upload, list, serve and delete files kept beside the database."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from veloce import APIRouter, Body, Depends, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import current_actor
from notesmcp.services import attachments as service
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import AttachmentResponse, AttachmentsListResponse, OkResponse

router = APIRouter(prefix="/attachments", tags=["attachments"])
items_router = APIRouter(prefix="/items", tags=["attachments"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@items_router.get("/{item_id}/attachments")
async def list_item_attachments(agg: _Agg, item_id: str) -> AttachmentsListResponse:
    """The files attached to an item, with the URL each is served from."""
    found = await service.list_for_item(agg, item_id)
    return AttachmentsListResponse.model_validate({"attachments": found})


@items_router.post("/{item_id}/attachments", dependencies=[needs_scope("write")])
async def upload_attachment(
    agg: _Agg,
    item_id: str,
    file_name: Annotated[str, Body(embed=True)],
    content_base64: Annotated[str, Body(embed=True)],
) -> AttachmentResponse:
    """Attach a file (base64 in JSON, up to 5 MiB) to an item."""
    actor = current_actor()
    stored = await service.store(
        agg,
        item_id,
        file_name=file_name,
        content_base64=content_base64,
        added_by=actor.label if actor else "you",
    )
    return AttachmentResponse(**stored)


@router.get("/{attachment_id}/file")
async def serve_attachment(agg: _Agg, attachment_id: str) -> Response:
    """The attachment's bytes: inline for images and PDFs, a download for everything else."""
    row, body = await service.read(agg, attachment_id)
    inline = row["mime_type"] in service.INLINE_TYPES
    disposition = "inline" if inline else "attachment"
    return Response(
        body=body,
        content_type=row["mime_type"] if inline else "application/octet-stream",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['file_name'])}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
            # Not kept by the browser cache: the bytes must not outlive a sign-out.
            "Cache-Control": "private, no-store",
        },
    )


@router.delete("/{attachment_id}", dependencies=[needs_scope("write")])
async def delete_attachment(agg: _Agg, attachment_id: str) -> OkResponse:
    """Remove an attachment and its stored file."""
    await service.remove(agg, attachment_id)
    return OkResponse()


__all__ = ["router"]
