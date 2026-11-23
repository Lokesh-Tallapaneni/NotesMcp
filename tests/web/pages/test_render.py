"""The asset cache-buster follows every shipped page asset."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from notesmcp.web.pages import _render

STATIC = Path(_render.__file__).resolve().parent.parent / "static"


@pytest.mark.parametrize("name", ["notes.js", "upcoming.js", "attachments.js", "ds.js", "ds.css"])
def test_touching_a_page_asset_changes_the_version(name: str) -> None:
    path = STATIC / name
    before = path.stat()
    newest = max(p.stat().st_mtime for p in STATIC.iterdir() if p.is_file())
    try:
        os.utime(path, (before.st_atime, newest + 100))
        assert _render._asset_version() == str(int(newest + 100))
    finally:
        os.utime(path, (before.st_atime, before.st_mtime))


def test_a_file_that_is_not_a_page_asset_does_not_change_the_version(tmp_path: Path) -> None:
    stray = STATIC / "notes.js.orig"
    assert not stray.exists()
    newest = _render._asset_version()
    stray.write_text("x", encoding="utf-8")
    try:
        os.utime(stray, (0, int(newest) + 100))
        assert _render._asset_version() == newest
    finally:
        stray.unlink()
