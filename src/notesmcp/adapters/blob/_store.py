"""Blob-store abstraction: download / upload an opaque byte payload."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class BlobStore(Protocol):
    """A remote store holding one opaque blob (the serialized dataset)."""

    name: str  # e.g. "dropbox" | "s3" | "gdrive"
    identity: dict[str, str]

    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def download(self) -> bytes | None: ...
    async def size(self) -> int | None:
        """The blob's size in bytes from its metadata, without downloading it; None if absent."""
        ...

    async def upload(self, data: bytes) -> None: ...
    def describe(self) -> str: ...


__all__ = ["BlobStore"]
