"""Item attachments: validated storage on disk, listing, reading and removal.

Files are stored under a server-generated name, so a client-supplied file name never reaches the
filesystem. The content type is decided from the bytes, and only images and PDFs are ever served
inline; everything else downloads. SVG and HTML are therefore never rendered same-origin.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
from pathlib import Path
from typing import Any, Final, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import ConfigError, NotFoundError, ValidationError
from notesmcp.core.ids import new_item_id
from notesmcp.core.paths import attachment_file_url
from notesmcp.services._shared import require_item
from notesmcp.services.pagination import Page, clip_limit, paged_window, query_fingerprint

MAX_ATTACHMENT_BYTES: Final[int] = limits.MAX_ATTACHMENT_BYTES
_MAX_NAME_LEN: Final[int] = 120
INLINE_TYPES: Final[frozenset[str]] = frozenset(
    {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf"}
)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def sniff_image_type(data: bytes) -> str | None:
    """Return an image/* content-type for known magic bytes; None otherwise.

    Deliberately omits SVG. SVG payloads served same-origin are an XSS vector
    (inline ``<script>`` runs when the URL is opened directly or embedded via
    ``<object>``), and any Azure-write-capable user can upload one. Treat
    unrecognised payloads as ``application/octet-stream``.
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def attachments_dir(agg: AggregatorService) -> Path:
    """Where uploaded files live (``NOTESMCP_ATTACHMENTS_PATH``, default beside the database)."""
    path = agg.settings.attachments_path
    if path is None:
        raise ConfigError("attachments_path is not set; Settings fills it in at startup")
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
    return sniff_image_type(data) or "application/octet-stream"


class AttachmentView(TypedDict):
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


def public_view(row: dict[str, Any]) -> AttachmentView:
    """The attachment as the API shows it, with the URL it is served from."""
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
        "inline": row["mime_type"] in INLINE_TYPES,
        "url": attachment_file_url(str(row["id"])),
    }


async def list_for_item(agg: AggregatorService, item_id: str) -> list[AttachmentView]:
    """The files attached to an item."""
    await require_item(agg, item_id)
    return [public_view(r) for r in await agg.cache.list_attachments(item_id)]


async def store(
    agg: AggregatorService, item_id: str, *, file_name: str, content_base64: str, added_by: str
) -> AttachmentView:
    """Validate and save an uploaded file, then record it."""
    await require_item(agg, item_id, "write")
    name = clean_file_name(file_name)
    try:
        data = await asyncio.to_thread(base64.b64decode, content_base64, validate=True)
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
    path = folder / attachment_id
    try:
        await asyncio.to_thread(path.write_bytes, data)
        await agg.cache.add_attachment(
            id=attachment_id,
            item_id=item_id,
            file_name=name,
            mime_type=detect_mime(data),
            size_bytes=len(data),
            stored_name=attachment_id,
            added_by=added_by,
            created_at=agg.clock().isoformat(),
        )
    except Exception:
        # No row points at the file, so nothing would ever remove it.
        await asyncio.to_thread(path.unlink, missing_ok=True)
        raise
    row = await agg.cache.get_attachment(attachment_id)
    if row is None:
        raise NotFoundError(f"attachment {attachment_id} vanished right after it was saved")
    return public_view(row)


async def read(agg: AggregatorService, attachment_id: str) -> tuple[dict[str, Any], bytes]:
    """The attachment row and its bytes."""
    row = await agg.cache.get_attachment(attachment_id)
    if row is None or not row["stored_name"]:
        raise NotFoundError(f"attachment not found: {attachment_id}")
    # Second line of defence: the fenced cache already hides an attachment outside the caller's
    # projects, but check the item too, so a fenced key cannot read it even if a future caller
    # passes an unfenced aggregator here (as list_for_item/store/remove already do).
    await require_item(agg, str(row["item_id"]))
    path = attachments_dir(agg) / str(row["stored_name"])
    try:
        body = await asyncio.to_thread(path.read_bytes)
    except FileNotFoundError as exc:
        raise NotFoundError(f"attachment file is missing: {attachment_id}") from exc
    return row, body


async def remove(agg: AggregatorService, attachment_id: str) -> None:
    """Delete the record and its stored file."""
    row = await agg.cache.get_attachment(attachment_id)
    if row is None:
        raise NotFoundError(f"attachment not found: {attachment_id}")
    await require_item(agg, str(row["item_id"]), "write")
    await agg.cache.delete_attachment(attachment_id)
    if row["stored_name"]:
        path = attachments_dir(agg) / str(row["stored_name"])
        await asyncio.to_thread(path.unlink, missing_ok=True)


async def page_for_item(
    agg: AggregatorService, item_id: str, *, limit: int, cursor: str | None
) -> Page[AttachmentView]:
    """The files attached to an item, a page at a time."""
    size = clip_limit(limit)  # a bad limit is refused before the item is looked up
    found = await list_for_item(agg, item_id)
    return paged_window(found, cursor, size, query_fingerprint("attachments", item_id))
