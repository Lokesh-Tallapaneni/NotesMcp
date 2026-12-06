"""Google Drive implementation of the BlobStore protocol."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

import httpx

from notesmcp.adapters.blob._http_store import HttpBlobStoreBase
from notesmcp.adapters.blob._oauth import RefreshTokenAuth
from notesmcp.adapters.blob._registry import register_store
from notesmcp.core.errors import ConfigError

_BASE = "https://www.googleapis.com"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_FILE_ID = re.compile(r"[A-Za-z0-9_-]+")


@register_store("gdrive")
class GoogleDriveStore(HttpBlobStoreBase):
    """Stores the dataset blob as a single Google Drive file."""

    name = "gdrive"
    _LABEL = "Google Drive"

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        file_id: str,
        request_timeout: float = 30.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not _FILE_ID.fullmatch(file_id):
            raise ConfigError(f"google drive file id is not valid: {file_id!r}")
        super().__init__(request_timeout=request_timeout)
        self._auth = RefreshTokenAuth(
            label="google drive",
            token_url=_TOKEN_URL,
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
            client_names="client ID or client secret",
            clock=clock,
        )
        self._file_id = file_id
        self.identity: dict[str, str] = {"file_id": file_id}

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=_BASE,
            auth=self._auth,
            headers={"User-Agent": "notesmcp/0.x"},
            timeout=self._timeout,
        )

    async def _probe(self, http: httpx.AsyncClient) -> httpx.Response:
        return await http.get(f"/drive/v3/files/{self._file_id}")

    def _check_probe(self, resp: httpx.Response) -> None:
        if resp.status_code == 401:
            raise ConfigError("google drive auth failed")
        if resp.status_code == 404:
            raise ConfigError(f"google drive file not found: {self._file_id}")
        if resp.status_code != 200:
            raise self.failed("probe", resp)

    async def download(self) -> bytes | None:
        resp = await self.call(
            lambda http: http.get(f"/drive/v3/files/{self._file_id}", params={"alt": "media"})
        )
        if resp.status_code != 200:
            raise self.failed("download", resp)
        return resp.content if resp.content else None

    async def size(self) -> int | None:
        resp = await self.call(
            lambda http: http.get(f"/drive/v3/files/{self._file_id}", params={"fields": "size"})
        )
        if resp.status_code != 200:
            raise self.failed("metadata", resp)
        size = int(resp.json().get("size") or 0)
        return size or None

    async def upload(self, data: bytes) -> None:
        resp = await self.call(
            lambda http: http.patch(
                f"/upload/drive/v3/files/{self._file_id}",
                params={"uploadType": "media"},
                headers={"Content-Type": "application/json"},
                content=data,
            )
        )
        if resp.status_code != 200:
            raise self.failed("upload", resp)

    def describe(self) -> str:
        return f"gdrive:{self._file_id}"


__all__ = ["GoogleDriveStore"]
