"""The shared browser client is one script split across files that load in this order."""

from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"
NAMES = (
    "ds.js",
    "liststeps.js",
    "live.js",
    "charts.js",
    "pickers.js",
    "capture.js",
    "palette.js",
    "chrome.js",
)


def text() -> str:
    return "\n".join((STATIC / name).read_text(encoding="utf-8") for name in NAMES)
