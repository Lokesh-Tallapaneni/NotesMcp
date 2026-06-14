"""Blob-store abstraction: download / upload an opaque byte payload."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class _BlobStore(Protocol):
    """A remote store holding one opaque blob (the serialized dataset)."""

    name: str  # e.g. "dropbox" | "s3" | "gdrive"
    identity: dict[str, str]

    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def download(self) -> bytes | None: ...
    async def upload(self, data: bytes) -> None: ...
    def describe(self) -> str: ...


class _FakeBlobStore:
    """In-memory _BlobStore for tests — holds the blob in a bytes attribute."""

    name = "fake"

    def __init__(self, initial: bytes | None = None) -> None:
        self._data: bytes | None = initial
        self.upload_count = 0
        self.identity: dict[str, str] = {}

    async def open(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def download(self) -> bytes | None:
        return self._data

    async def upload(self, data: bytes) -> None:
        self._data = data
        self.upload_count += 1

    def describe(self) -> str:
        return "fake-blob-store"
