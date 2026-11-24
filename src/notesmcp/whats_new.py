"""The short "what changed" note shown once after an update (``whats_new.md``, newest first)."""

from __future__ import annotations

from importlib import resources


def _text() -> str:
    try:
        return resources.files("notesmcp").joinpath("whats_new.md").read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return ""


def latest() -> tuple[str, list[str]]:
    """The newest release heading and its bullet lines; ("", []) when there is no note."""
    release, notes = "", []
    for line in _text().splitlines():
        if line.startswith("## "):
            if release:
                break
            release = line[3:].strip()
        elif release and line.startswith("- "):
            notes.append(line[2:].strip())
    return release, notes
