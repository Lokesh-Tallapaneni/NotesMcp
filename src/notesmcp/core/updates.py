"""What the server knows about app updates; the desktop and headless builds supply the channel."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class UpdateStatus:
    """The last check: the newer version (None when up to date) and whether it is ready."""

    current: str
    checked_at: datetime | None = None
    version: str | None = None
    downloaded: bool = False
    # Why a downloaded update was not trusted (it is deleted, never installed).
    refused: str | None = None
    # Why the check itself failed (offline, feed missing); the next check tries again.
    error: str | None = None


class UpdateChannel(Protocol):
    """Finds, verifies and installs updates for a packaged build."""

    def status(self) -> UpdateStatus: ...

    async def check(self) -> UpdateStatus: ...

    async def apply(self) -> None: ...

    async def tick(self, now: datetime) -> None:
        """Run from the scheduled job: check daily, and apply at the set hour when headless."""
        ...


__all__ = ["UpdateChannel", "UpdateStatus"]
