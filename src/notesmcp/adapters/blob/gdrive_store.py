"""Google Drive implementation of the _BlobStore protocol."""

from __future__ import annotations

import logging

import httpx

from notesmcp.adapters.blob._registry import register_store
from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BACKEND = "blob"
_BASE = "https://www.googleapis.com"


@register_store("gdrive")
class _GoogleDriveStore:
    """Stores the dataset blob as a single Google Drive file."""

    name = "gdrive"

    def __init__(self, *, token: str, file_id: str, request_timeout: float = 30.0) -> None:
        self._token = token
        self._file_id = file_id
        self.identity: dict[str, str] = {"file_id": file_id}
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None

    async def open(self) -> None:
        self._http = httpx.AsyncClient(
            base_url=_BASE,
            headers={"Authorization": f"Bearer {self._token}", "User-Agent": "notesmcp/0.x"},
            timeout=self._timeout,
        )
        try:
            resp = await self._http.get(f"/drive/v3/files/{self._file_id}")
        except httpx.HTTPError as e:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Google Drive: {type(e).__name__}",
            ) from e
        if resp.status_code == 401:
            await self._http.aclose()
            self._http = None
            raise ConfigError("google drive auth failed")
        if resp.status_code == 404:
            await self._http.aclose()
            self._http = None
            raise ConfigError(f"google drive file not found: {self._file_id}")
        if resp.status_code != 200:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"google drive probe failed: {resp.status_code}",
            )

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _require_http(self) -> httpx.AsyncClient:
        if self._http is None:
            raise AdapterError(backend=_BACKEND, message="store not opened")
        return self._http

    async def download(self) -> bytes | None:
        http = self._require_http()
        try:
            resp = await http.get(
                f"/drive/v3/files/{self._file_id}",
                params={"alt": "media"},
            )
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Google Drive: {type(e).__name__}",
            ) from e
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"google drive download failed: {resp.status_code}",
            )
        return resp.content if resp.content else None

    async def upload(self, data: bytes) -> None:
        http = self._require_http()
        try:
            resp = await http.patch(
                f"/upload/drive/v3/files/{self._file_id}",
                params={"uploadType": "media"},
                headers={"Content-Type": "application/json"},
                content=data,
            )
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Google Drive: {type(e).__name__}",
            ) from e
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"google drive upload failed: {resp.status_code}",
            )

    def describe(self) -> str:
        return f"gdrive:{self._file_id}"
