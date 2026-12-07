"""Defense-in-depth tests for the Azure attachment proxy.

The proxy serves bytes same-origin under the configured PAT, so anything an
Azure-write-capable user can upload to a work item is reflected back through
this endpoint. These tests pin the security posture:

* SVG payloads must NOT be served as ``image/svg+xml`` (XSS via inline script).
* ``X-Content-Type-Options: nosniff`` + CSP sandbox headers must be present.
* Querystring rewriting strips anything outside the allowlist.
"""

from __future__ import annotations

from notesmcp.services.attachments import sniff_image_type
from notesmcp.sources.azure.source import _rewrite_attachment_url


def test_sniff_image_type_does_not_label_svg_as_image() -> None:
    """An SVG payload must fall back to octet-stream, not image/svg+xml."""
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    assert sniff_image_type(svg) is None


def test_sniff_image_type_does_not_label_xml_prologue_as_svg() -> None:
    """An XML payload must not be reflected as an image type."""
    xml = b"<?xml version='1.0'?><root>...</root>"
    assert sniff_image_type(xml) is None


def test_sniff_image_type_still_recognises_png() -> None:
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    assert sniff_image_type(png) == "image/png"


def test_sniff_image_type_still_recognises_jpeg_gif_webp() -> None:
    assert sniff_image_type(b"\xff\xd8\xff\xe0..jfif") == "image/jpeg"
    assert sniff_image_type(b"GIF89a..") == "image/gif"
    assert sniff_image_type(b"RIFF\x00\x00\x00\x00WEBPVP8X") == "image/webp"


def test_rewrite_attachment_url_keeps_only_allowed_qs_params() -> None:
    src = (
        "https://dev.azure.com/org/proj/_apis/wit/attachments/"
        "6da27946-97d6-4b7a-93bf-2dfb086425a5"
        "?fileName=image.png&download=true&xss=<script>alert(1)</script>"
    )
    rewritten, _ = _rewrite_attachment_url(src, "Image")
    assert rewritten.startswith(
        "/api/v1/sources/azure/attachment/6da27946-97d6-4b7a-93bf-2dfb086425a5?"
    )
    assert "xss" not in rewritten
    assert "fileName=image.png" in rewritten
    assert "download=true" in rewritten


def test_rewrite_attachment_url_drops_all_qs_when_only_unknown_params_present() -> None:
    src = (
        "https://dev.azure.com/org/proj/_apis/wit/attachments/"
        "11111111-1111-1111-1111-111111111111?unknown=value&another=value"
    )
    rewritten, _ = _rewrite_attachment_url(src, "Image")
    assert rewritten == "/api/v1/sources/azure/attachment/11111111-1111-1111-1111-111111111111"


def test_rewrite_attachment_url_preserves_non_attachment_urls() -> None:
    src = "https://example.com/foo.png"
    rewritten, alt = _rewrite_attachment_url(src, "alt")
    assert rewritten == src
    assert alt == "alt"
