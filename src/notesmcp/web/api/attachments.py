"""Item attachments: upload, list, serve and delete files kept beside the database.

Files are stored under a server-generated name, so a client-supplied file name never reaches the
filesystem. The content type is decided from the bytes, and only images and PDFs are ever served
inline; everything else downloads. SVG and HTML are therefore never rendered same-origin.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Final
from urllib.parse import quote

from veloce import APIRouter, Body, Depends, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import new_item_id
from notesmcp.security.scope import current_actor, require_scope
from notesmcp.web.api.sources import _sniff_image_type
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/attachments", tags=["attachments"])
items_router = APIRouter(prefix="/items", tags=["attachments"])
routers = (router, items_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]

MAX_ATTACHMENT_BYTES: Final[int] = 5 * 1024 * 1024
_MAX_NAME_LEN: Final[int] = 120
_INLINE_TYPES: Final[frozenset[str]] = frozenset(
    {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf"}
)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def attachments_dir(agg: AggregatorService) -> Path:
    """Where uploaded files live (``NOTESMCP_ATTACHMENTS_PATH``, default beside the database)."""
    path = agg.settings.attachments_path
    assert path is not None  # filled in by Settings
    return path


def clean_file_name(raw: str) -> str:
    """Keep only a plain file name: no directories, no control characters, bounded length."""
    name = _CONTROL_CHARS.sub("", raw.replace("\\", "/").rsplit("/", 1)[-1]).strip()
    if name in {"", ".", ".."}:
        raise ValidationError(field="file_name", reason="file name must not be empty")
    return name[:_MAX_NAME_LEN]


def detect_mime(data: bytes) -> str:
    """The content type implied by the bytes; unknown content is an opaque download."""
    if data[:5] == b"%PDF-":
        return "application/pdf"
    return _sniff_image_type(data) or "application/octet-stream"


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "item_id": row["item_id"],
        "file_name": row["file_name"],
        "mime_type": row["mime_type"],
        "size_bytes": row["size_bytes"],
        "source": row["source"],
        "upstream_url": row["upstream_url"],
        "added_by": row["added_by"],
        "created_at": row["created_at"],
        "inline": row["mime_type"] in _INLINE_TYPES,
        "url": f"/api/v1/attachments/{row['id']}/file",
    }


async def _require_item(agg: AggregatorService, item_id: str) -> None:
    if await agg.cache.get_item_row(item_id) is None:
        raise NotFoundError(f"item not found: {item_id}")


@items_router.get("/{item_id}/attachments")
async def list_item_attachments(agg: _Agg, item_id: str) -> dict[str, Any]:
    """The files attached to an item, with the URL each is served from."""
    await _require_item(agg, item_id)
    return {"attachments": [_public(r) for r in await agg.cache.list_attachments(item_id)]}


@items_router.post("/{item_id}/attachments")
async def upload_attachment(
    agg: _Agg,
    item_id: str,
    file_name: Annotated[str, Body(embed=True)],
    content_base64: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Attach a file (base64 in JSON, up to 5 MiB) to an item."""
    require_scope("write")
    await _require_item(agg, item_id)
    name = clean_file_name(file_name)
    try:
        data = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError(field="content_base64", reason="not valid base64") from exc
    if not data:
        raise ValidationError(field="content_base64", reason="file is empty")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValidationError(
            field="content_base64",
            reason=f"file is larger than {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MiB",
        )
    attachment_id = str(new_item_id())
    folder = attachments_dir(agg)
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread((folder / attachment_id).write_bytes, data)
    actor = current_actor()
    await agg.cache.add_attachment(
        id=attachment_id,
        item_id=item_id,
        file_name=name,
        mime_type=detect_mime(data),
        size_bytes=len(data),
        stored_name=attachment_id,
        added_by=actor.label if actor else "you",
        created_at=datetime.now(UTC).isoformat(),
    )
    row = await agg.cache.get_attachment(attachment_id)
    assert row is not None
    return _public(row)


@router.get("/{attachment_id}/file")
async def serve_attachment(agg: _Agg, attachment_id: str) -> Response:
    """The attachment's bytes: inline for images and PDFs, a download for everything else."""
    row = await agg.cache.get_attachment(attachment_id)
    if row is None or not row["stored_name"]:
        raise NotFoundError(f"attachment not found: {attachment_id}")
    path = attachments_dir(agg) / str(row["stored_name"])
    try:
        body = await asyncio.to_thread(path.read_bytes)
    except FileNotFoundError as exc:
        raise NotFoundError(f"attachment file is missing: {attachment_id}") from exc
    inline = row["mime_type"] in _INLINE_TYPES
    disposition = "inline" if inline else "attachment"
    return Response(
        body=body,
        content_type=row["mime_type"] if inline else "application/octet-stream",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['file_name'])}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.delete("/{attachment_id}")
async def delete_attachment(agg: _Agg, attachment_id: str) -> dict[str, bool]:
    """Remove an attachment and its stored file."""
    require_scope("write")
    row = await agg.cache.get_attachment(attachment_id)
    if row is None:
        raise NotFoundError(f"attachment not found: {attachment_id}")
    await agg.cache.delete_attachment(attachment_id)
    if row["stored_name"]:
        path = attachments_dir(agg) / str(row["stored_name"])
        await asyncio.to_thread(path.unlink, missing_ok=True)
    return {"ok": True}


__all__ = ["MAX_ATTACHMENT_BYTES", "clean_file_name", "detect_mime", "router"]
