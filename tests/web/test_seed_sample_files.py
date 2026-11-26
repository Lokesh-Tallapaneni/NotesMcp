"""The seed scripts attach real files: a multi-page PDF with text and an EXIF-rotated JPEG."""

from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from _sample_files import SPEC_PAGES, jpeg_rotated, pdf, png


def test_the_pdf_has_one_page_per_entry_with_its_text_and_a_valid_xref() -> None:
    data = pdf(SPEC_PAGES)
    assert data.startswith(b"%PDF-1.4") and data.rstrip().endswith(b"%%EOF")
    assert data.count(b"/Type /Page ") == len(SPEC_PAGES)
    assert b"(Payment retry spec v2) Tj" in data and b"(3. Rollout) Tj" in data
    start = int(re.search(rb"startxref\n(\d+)", data).group(1))  # type: ignore[union-attr]
    assert data[start:].startswith(b"xref")
    offsets = [int(o) for o in re.findall(rb"(\d{10}) 00000 n", data)]
    assert all(
        data[o:].split(b" ", 1)[0].isdigit() and b" 0 obj" in data[o : o + 16] for o in offsets
    )


def test_the_jpeg_is_a_baseline_image_with_an_exif_orientation() -> None:
    data = jpeg_rotated()
    assert data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9"
    assert data[2:4] == b"\xff\xe1" and data[6:12] == b"Exif\x00\x00"
    tag, kind, count, value = struct.unpack(">HHIH", data[22:32])
    assert (tag, kind, count, value) == (0x0112, 3, 1, 6)
    sof = data.index(b"\xff\xc0")
    height, width = struct.unpack(">HH", data[sof + 5 : sof + 9])
    assert (width, height) == (64, 32)


def test_the_png_is_a_real_png() -> None:
    data = png(10, 5, (1, 2, 3))
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", data[16:24]) == (10, 5)


def test_both_seed_scripts_use_the_real_files() -> None:
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    for name in ("seed_scale.py", "seed_realistic.py"):
        text = (scripts / name).read_text(encoding="utf-8")
        assert "from _sample_files import" in text and "jpeg_rotated()" in text, name
