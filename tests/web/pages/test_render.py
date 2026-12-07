"""The asset cache-buster follows every shipped page asset."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from notesmcp.web.pages import _render

STATIC = Path(_render.__file__).resolve().parent.parent / "static"


@pytest.fixture
def static(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private copy of the static folder: parallel workers must not see each other's changes."""
    copy = tmp_path / "static"
    copy.mkdir()
    for p in STATIC.iterdir():
        if p.is_file():
            shutil.copy2(p, copy / p.name)
    monkeypatch.setattr(_render, "_STATIC", copy)
    monkeypatch.setattr(_render, "_memo", None)
    return copy


@pytest.mark.parametrize("name", ["notes.js", "upcoming.js", "attachments.js", "ds.js", "ds.css"])
def test_touching_a_page_asset_changes_the_version(static: Path, name: str) -> None:
    path = static / name
    newest = max(p.stat().st_mtime for p in static.iterdir() if p.is_file())
    os.utime(path, (path.stat().st_atime, newest + 100))
    assert _render._asset_version() == str(int(newest + 100))


def test_a_file_that_is_not_a_page_asset_does_not_change_the_version(static: Path) -> None:
    newest = _render._asset_version()
    stray = static / "notes.js.orig"
    stray.write_text("x", encoding="utf-8")
    os.utime(stray, (0, int(newest) + 100))
    _render._memo = None
    assert _render._asset_version() == newest
