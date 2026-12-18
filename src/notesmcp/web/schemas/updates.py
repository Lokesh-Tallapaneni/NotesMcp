"""App updates (the shell chip and Settings, Data)."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel


class UpdateStatusResponse(WireModel):
    # False when run from source or an uninstalled copy: updates come from the package manager.
    packaged: bool
    current: str
    # The newer version, or null when up to date or not checked yet.
    version: str | None
    # True once the download matched the signed release list and can be installed.
    downloaded: bool
    # Why a download was not trusted (it was deleted, not installed).
    refused: str | None
    # Why the last check failed (offline, feed missing); the next check tries again.
    error: str | None
    checked_at: str | None
    # The desktop app can uninstall itself from Settings (Windows and the Linux AppImage).
    can_uninstall: bool
    # Deleting the data along with the app is only for a person at this computer.
    can_delete_data: bool
