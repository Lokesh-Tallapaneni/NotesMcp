"""Reading an attachment as an agent: a picture scaled down, or text by page."""

from __future__ import annotations

import base64
import io
from typing import Any

import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from notesmcp.services import attachment_content, attachments
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call, mcp_raw


def _pdf(*pages: str, password: str | None = None) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for text in pages:
        page = writer.add_blank_page(300, 300)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _image(mode: str, size: tuple[int, int], kind: str) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size).save(out, kind)
    return out.getvalue()


async def _attached(data: bytes, name: str = "f") -> tuple[Any, str]:
    svc = await make_service()
    server = await make_server(svc)
    item = await mcp_call(server, "create_item", title="T")
    made = await attachments.store(
        svc, item["id"], file_name=name,
        content_base64=base64.b64encode(data).decode(), added_by="t",
    )  # fmt: skip
    return server, made["id"]


@pytest.mark.parametrize(
    ("mode", "kind", "mime"), [("RGB", "PNG", "image/jpeg"), ("RGBA", "PNG", "image/png")]
)
async def test_a_picture_comes_back_scaled_as_an_image(mode: str, kind: str, mime: str) -> None:
    server, file_id = await _attached(_image(mode, (3000, 1000), kind))
    [block] = (await mcp_raw(server, "read_attachment", attachment_id=file_id))["content"]
    assert (block["type"], block["mimeType"]) == ("image", mime)
    with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as shown:
        assert max(shown.size) == attachment_content.IMAGE_SIDE


async def test_a_pdf_answers_its_text_page_by_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attachment_content, "TEXT_CHARS", 12)
    server, file_id = await _attached(_pdf("first one", "second", "x"))
    got = await mcp_call(server, "read_attachment", attachment_id=file_id)
    assert (got["text"], got["pages"], got["next_page"]) == ("first one", 3, 2)
    rest = await mcp_call(server, "read_attachment", attachment_id=file_id, page=2)
    assert (rest["text"].split(), rest["next_page"]) == (["second", "x"], None)
    with pytest.raises(McpToolError, match="3 pages"):
        await mcp_call(server, "read_attachment", attachment_id=file_id, page=4)


async def test_a_pdf_without_text_says_it_may_be_scanned() -> None:
    server, file_id = await _attached(_pdf(""))
    assert "scanned" in (await mcp_call(server, "read_attachment", attachment_id=file_id))["note"]


async def test_a_text_file_answers_in_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attachment_content, "TEXT_CHARS", 4)
    server, file_id = await _attached("héllo".encode())
    got = await mcp_call(server, "read_attachment", attachment_id=file_id)
    assert (got["text"], got["next_page"]) == ("héll", 2)
    assert (await mcp_call(server, "read_attachment", attachment_id=file_id, page=2))["text"] == "o"


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"\x89PNG\r\n\x1a\nbroken", "damaged"),
        (b"%PDF-1.7 broken", "damaged"),
        (_pdf("x", password="pw"), "password"),
        (b"PK\x03\x04\x00\xff", "only images"),
    ],
    ids=["broken picture", "broken pdf", "locked pdf", "zip"],
)
async def test_a_file_that_cannot_be_read_says_why(data: bytes, why: str) -> None:
    server, file_id = await _attached(data)
    with pytest.raises(McpToolError, match=why) as refused:
        await mcp_call(server, "read_attachment", attachment_id=file_id)
    assert refused.value.code == "unreadable_file"
    file = refused.value.details["file"]
    assert file["file_name"] == "f" and file["size_bytes"] == len(data) and file["mime_type"]
    assert file["url"] == f"/api/v1/attachments/{file_id}/file"


async def test_hostile_files_are_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(attachment_content, "IMAGE_MAX_PIXELS", 10)
    server, file_id = await _attached(_image("L", (9, 9), "PNG"))
    with pytest.raises(McpToolError, match="too large"):
        await mcp_call(server, "read_attachment", attachment_id=file_id)
    monkeypatch.setattr(attachment_content, "PDF_SECONDS", -1.0)
    server, file_id = await _attached(_pdf("x"))
    with pytest.raises(McpToolError, match="too long"):
        await mcp_call(server, "read_attachment", attachment_id=file_id)
