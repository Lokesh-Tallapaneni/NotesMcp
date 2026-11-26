"""Small real files for the seed scripts, built in memory with the standard library only.

``png`` is a solid-colour image, ``pdf`` a multi-page PDF with real text (Helvetica, one
paragraph a page), and ``jpeg_rotated`` a real baseline JPEG, light on top and dark below, whose
EXIF orientation says "turn 90 degrees clockwise": a viewer that honours EXIF shows it taller
than wide with the light half on the right.
"""

from __future__ import annotations

import io
import struct
import zlib


def png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def _pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf(pages: list[list[str]]) -> bytes:
    """A PDF with one page per entry; each line of a page is drawn as text."""
    font = 3 + 2 * len(pages)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
    ]
    for i, lines in enumerate(pages):
        content = (
            "BT /F1 14 Tf 18 TL 72 720 Td "
            + " ".join(f"({_pdf_text(line)}) Tj T*" for line in lines)
            + " ET"
        )
        stream = content.encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    )
    return out.getvalue()


# The standard JPEG luminance DC table (category -> code), and a one-symbol AC table (end of block).
_DC_CODES = [
    "00", "010", "011", "100", "101", "110", "1110", "11110", "111110", "1111110", "11111110",
    "111111110",
]  # fmt: skip
_DC_BITS = [0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0]
_DC_DIVISOR = 16  # the DC quantiser: a block's mean grey = 128 + coefficient * 16 / 8


def _segment(marker: int, payload: bytes) -> bytes:
    return struct.pack(">HH", 0xFF00 | marker, len(payload) + 2) + payload


def _dc_bits(diff: int) -> str:
    size = abs(diff).bit_length()
    if size == 0:
        return _DC_CODES[0]
    value = diff if diff > 0 else diff + (1 << size) - 1
    return _DC_CODES[size] + format(value, f"0{size}b")


def jpeg_rotated(width: int = 64, height: int = 32, orientation: int = 6) -> bytes:
    """A grey baseline JPEG (multiples of 8 px), light top half, with an EXIF orientation tag."""
    if width % 8 or height % 8:
        raise ValueError("width and height must be multiples of 8")
    exif = (
        b"Exif\x00\x00MM\x00*\x00\x00\x00\x08"
        + struct.pack(">H", 1)
        + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0)
        + struct.pack(">I", 0)
    )
    quant = bytes([0, _DC_DIVISOR] + [1] * 63)
    frame = struct.pack(">BHHB", 8, height, width, 1) + bytes([1, 0x11, 0])
    dc_table = bytes([0x00]) + bytes(_DC_BITS) + bytes(range(12))
    ac_table = bytes([0x10]) + bytes([1] + [0] * 15) + bytes([0x00])  # "0" = end of block
    scan = bytes([1, 1, 0x00, 0, 63, 0])
    bits, previous = [], 0
    for row in range(height // 8):
        level = 48 if row < height // 16 else -48  # light top half, dark bottom half
        for _ in range(width // 8):
            bits.append(_dc_bits(level - previous) + "0")
            previous = level
    stream = "".join(bits)
    stream += "1" * (-len(stream) % 8)
    data = bytes(int(stream[i : i + 8], 2) for i in range(0, len(stream), 8))
    data = data.replace(b"\xff", b"\xff\x00")
    return (
        b"\xff\xd8"
        + _segment(0xE1, exif)
        + _segment(0xDB, quant)
        + _segment(0xC0, frame)
        + _segment(0xC4, dc_table)
        + _segment(0xC4, ac_table)
        + _segment(0xDA, scan)
        + data
        + b"\xff\xd9"
    )


SPEC_PAGES = [
    ["Payment retry spec v2", "", "Retries back off exponentially: 1 s, 4 s, 16 s."],
    ["2. Idempotency", "", "Each request carries a key; a repeat returns the first answer."],
    ["3. Rollout", "", "Behind a flag for one week, then on for everyone."],
]
