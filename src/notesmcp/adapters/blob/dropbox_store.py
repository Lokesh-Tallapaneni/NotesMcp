"""Dropbox implementation of the _BlobStore protocol."""

from __future__ import annotations

import json
import logging

import httpx

from notesmcp.adapters.blob._registry import register_store
from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BACKEND = "blob"
_API = "https://api.dropboxapi.com"
_CONTENT = "https://content.dropboxapi.com"


@register_store("dropbox")
class _DropboxStore:
    """Stores the dataset blob as a single file in Dropbox."""

    name = "dropbox"

    def __init__(self, *, token: str, path: str, request_timeout: float = 30.0) -> None:
        self._token = token
        self._path = path
        self.identity: dict[str, str] = {"path": path}
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None

    async def open(self) -> None:
        self._http = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {self._token}",
                "User-Agent": "notesmcp/0.x",
            },
            timeout=self._timeout,
        )
        try:
            resp = await self._http.post(f"{_API}/2/users/get_current_account")
        except httpx.HTTPError as e:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Dropbox: {type(e).__name__}",
            ) from e
        if resp.status_code == 401:
            await self._http.aclose()
            self._http = None
            raise ConfigError("dropbox auth failed")
        if resp.status_code != 200:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"dropbox probe failed: {resp.status_code}",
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
            resp = await http.post(
                f"{_CONTENT}/2/files/download",
                headers={"Dropbox-API-Arg": json.dumps({"path": self._path})},
            )
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Dropbox: {type(e).__name__}",
            ) from e
        if resp.status_code == 409:
            return None  # path not found — blob does not exist yet
        if resp.status_code == 200:
            return resp.content
        raise AdapterError(
            backend=_BACKEND,
            message=f"dropbox download failed: {resp.status_code}",
        )

    async def upload(self, data: bytes) -> None:
        http = self._require_http()
        arg = {"path": self._path, "mode": "overwrite"}
        try:
            resp = await http.post(
                f"{_CONTENT}/2/files/upload",
                headers={
                    "Dropbox-API-Arg": json.dumps(arg),
                    "Content-Type": "application/octet-stream",
                },
                content=data,
            )
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Dropbox: {type(e).__name__}",
            ) from e
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"dropbox upload failed: {resp.status_code}",
            )

    def describe(self) -> str:
        return f"dropbox:{self._path}"
