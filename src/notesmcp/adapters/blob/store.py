"""Blob-store abstraction: download / upload an opaque byte payload."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class BlobStat:
    """What a store says about its blob without downloading it."""

    size: int
    # The store's own version marker; it changes whenever the content does.
    revision: str


@runtime_checkable
class BlobStore(Protocol):
    """A remote store holding one opaque blob (the serialized dataset)."""

    name: str  # e.g. "dropbox" | "s3" | "gdrive"
    identity: dict[str, str]

    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def download(self) -> bytes | None: ...
    async def stat(self) -> BlobStat | None:
        """The blob's size and revision from its metadata, without downloading it; None if
        it does not exist yet."""
        ...

    async def upload(self, data: bytes) -> None: ...
    def describe(self) -> str: ...


__all__ = ["BlobStat", "BlobStore"]
