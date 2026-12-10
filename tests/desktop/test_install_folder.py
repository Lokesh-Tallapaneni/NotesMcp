"""Velopack's Windows uninstaller deletes %LocalAppData%\\{packId} whole; notes live elsewhere."""

from __future__ import annotations

from notesmcp.config import _default_sqlite_path
from notesmcp.desktop.updates import PACK_ID


def test_the_install_folder_is_never_the_data_folder() -> None:
    # Both live in %LocalAppData% on Windows, whose folder names ignore case.
    assert PACK_ID.casefold() != _default_sqlite_path().parent.name.casefold()
