"""Item attachments: upload, list, serve and delete files kept beside the database."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from veloce import APIRouter, Body, Request, Response

from notesmcp.core.paths import attachment_file_url
from notesmcp.services import attachments as service
from notesmcp.services.pagination import clip_limit, paged_window, query_fingerprint
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    current_author,
    request_idempotency_key,
)
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import AttachmentResponse, AttachmentsListResponse

router = APIRouter(prefix="/attachments", tags=["attachments"])
items_router = APIRouter(prefix="/items", tags=["attachments"])
routers = (router, items_router)


@items_router.get(
    "/{item_id}/attachments",
    expose_as_mcp_tool=True,
    summary="List item attachments",
    mcp_description=(
        "The files attached to an item kept on this server: name, type, size, who added it "
        "and its URL. A synced item's own files are get_item's remote_attachments."
    ),
)
async def list_item_attachments(
    agg: Agg, item_id: str, limit: int = 100, cursor: str | None = None
) -> AttachmentsListResponse:
    """The files attached to an item, with the URL each is served from."""
    size = clip_limit(limit)
    found = await service.list_for_item(agg, item_id)
    page = paged_window(found, cursor, size, query_fingerprint("attachments", item_id))
    return AttachmentsListResponse.model_validate(
        {
            "items": page.window,
            "next_cursor": page.next_cursor,
            "limit": page.limit,
            "total": page.total,
        }
    )


@items_router.post("/{item_id}/attachments", dependencies=[needs_scope("write")])
async def upload_attachment(
    request: Request,
    agg: Agg,
    item_id: str,
    file_name: Annotated[str, Body(embed=True)],
    content_base64: Annotated[str, Body(embed=True)],
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> AttachmentResponse:
    """Attach a file (base64 in JSON, up to 5 MiB) to an item; a repeated key stores it once."""
    author = current_author()

    async def store() -> AttachmentResponse:
        stored = await service.store(
            agg,
            item_id,
            file_name=file_name,
            content_base64=content_base64,
            added_by=author,
        )
        return AttachmentResponse(**stored)

    made = await create_once(
        agg,
        AttachmentResponse,
        kind="attachment",
        key=request_idempotency_key(request, idempotency_key),
        fields={"item_id": item_id, "file_name": file_name, "content": content_base64},
        create=store,
        id_of=lambda a: a.id,
    )
    answer_created(attachment_file_url(made.id))
    return made


@router.get("/{attachment_id}/file")
async def serve_attachment(agg: Agg, attachment_id: str) -> Response:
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


@router.delete(
    "/{attachment_id}",
    dependencies=[needs_scope("write")],
    status_code=204,
    expose_as_mcp_tool=True,
    summary="Delete attachment",
    mcp_description="Remove a file attached to an item, and its stored copy, for good.",
)
async def delete_attachment(agg: Agg, attachment_id: str) -> None:
    """Remove an attachment and its stored file."""
    await service.remove(agg, attachment_id)


__all__ = ["router"]
