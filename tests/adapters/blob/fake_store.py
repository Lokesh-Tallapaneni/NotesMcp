"""In-memory blob store for tests."""

from __future__ import annotations


class FakeBlobStore:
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
