"""What an agent can read of an attachment: a picture small enough to look at, or text by page."""

from __future__ import annotations

import asyncio
import io
import time
from dataclasses import asdict, dataclass
from typing import Any, Final

from PIL import Image
from pypdf import PageObject, PdfReader
from pypdf.errors import PyPdfError

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import UnreadableFileError, ValidationError
from notesmcp.core.paths import attachment_file_url
from notesmcp.services import attachments

# The size models scale a picture down to themselves; more only costs the caller.
IMAGE_SIDE: Final = 1568
IMAGE_MAX_PIXELS: Final = 50_000_000
TEXT_CHARS: Final = 20_000
PDF_SECONDS: Final = 10.0
# pypdf needs many times a content stream's size in memory.
PDF_PAGE_BYTES: Final = 5_000_000

# One file at a time: a large one takes real memory and CPU.
_READING = asyncio.Semaphore(1)


@dataclass(frozen=True, slots=True)
class Picture:
    data: bytes
    mime_type: str


@dataclass(frozen=True, slots=True)
class TextPages:
    """Text from ``page`` on; ``next_page`` is where to go on, None at the end."""

    file_name: str
    mime_type: str
    page: int
    pages: int
    next_page: int | None
    text: str
    # A single page longer than one answer holds was cut.
    truncated: bool = False
    note: str | None = None

    def wire(self) -> dict[str, Any]:
        return asdict(self)


async def read_content(
    agg: AggregatorService, attachment_id: str, page: int
) -> Picture | TextPages:
    """An image scaled down, or up to ``TEXT_CHARS`` of a PDF's or text file's text."""
    if page < 1:
        raise ValidationError(field="page", reason="must be 1 or more")
    row, body = await attachments.read(agg, attachment_id)
    name, mime = str(row["file_name"]), str(row["mime_type"])
    try:
        async with _READING:
            if mime.startswith("image/"):
                return await asyncio.to_thread(_picture, body)
            if mime == "application/pdf":
                return await asyncio.to_thread(_pdf_text, name, body, page)
            return await asyncio.to_thread(_plain_text, name, body, page)
    except _Unreadable as exc:
        file = {
            "file_name": name,
            "mime_type": mime,
            "size_bytes": len(body),
            "url": attachment_file_url(attachment_id),
        }
        raise UnreadableFileError(reason=str(exc), file=file) from exc


class _Unreadable(Exception):
    """Why a file's content cannot be shown; ``read_content`` adds which file it is."""


def _picture(body: bytes) -> Picture:
    try:
        with Image.open(io.BytesIO(body), formats=("PNG", "JPEG", "GIF", "WEBP")) as image:
            if image.width * image.height > IMAGE_MAX_PIXELS:
                raise _Unreadable(f"the picture is too large ({image.width}x{image.height})")
            clear = "A" in image.getbands() or "transparency" in image.info
            image.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
            out = io.BytesIO()
            if clear:
                image.convert("RGBA").save(out, "PNG")
                return Picture(out.getvalue(), "image/png")
            image.convert("RGB").save(out, "JPEG", quality=85)
            return Picture(out.getvalue(), "image/jpeg")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise _Unreadable("the picture is damaged and cannot be read") from exc


def _pdf_text(name: str, body: bytes, page: int) -> TextPages:
    deadline = time.monotonic() + PDF_SECONDS
    try:
        reader = PdfReader(io.BytesIO(body))
        if reader.is_encrypted and not reader.decrypt(""):
            raise _Unreadable("the PDF needs a password")
        pages = len(reader.pages)
        _check_page(page, pages)
        found: list[str] = []
        size, at = 0, page
        while at <= pages:
            text = _page_text(reader.pages[at - 1], deadline)
            if found and size + len(text) > TEXT_CHARS:
                break
            found.append(text)
            size += len(text)
            at += 1
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise _Unreadable("the PDF is damaged and its text cannot be read") from exc
    text = "\n\n".join(found)
    return TextPages(
        file_name=name,
        mime_type="application/pdf",
        page=page,
        pages=pages,
        next_page=at if at <= pages else None,
        text=text[:TEXT_CHARS],
        truncated=len(text) > TEXT_CHARS,
        note=None if text.strip() else "No text on these pages: they may be scanned pictures.",
    )


def _page_text(page: PageObject, deadline: float) -> str:
    def in_time(*_: object) -> None:
        if time.monotonic() > deadline:
            raise _Unreadable("the PDF takes too long to read")

    in_time()
    contents = page.get_contents()
    if contents is not None and len(contents.get_data()) > PDF_PAGE_BYTES:
        raise _Unreadable("a page of the PDF is too large to read")
    return page.extract_text(visitor_operand_before=in_time).strip()


def _plain_text(name: str, body: bytes, page: int) -> TextPages:
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _Unreadable("only images, PDFs and UTF-8 text files can be read") from exc
    if "\0" in text:
        raise _Unreadable("only images, PDFs and UTF-8 text files can be read")
    pages = max(1, -(-len(text) // TEXT_CHARS))
    _check_page(page, pages)
    return TextPages(
        file_name=name,
        mime_type="text/plain",
        page=page,
        pages=pages,
        next_page=page + 1 if page < pages else None,
        text=text[(page - 1) * TEXT_CHARS : page * TEXT_CHARS],
    )


def _check_page(page: int, pages: int) -> None:
    if page > pages:
        raise ValidationError(field="page", reason=f"the file has {pages} pages")
