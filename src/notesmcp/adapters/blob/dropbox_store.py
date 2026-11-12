"""Dropbox implementation of the _BlobStore protocol."""

from __future__ import annotations

import json

import httpx

from notesmcp.adapters.blob._http_store import HttpBlobStoreBase
from notesmcp.adapters.blob._registry import register_store
from notesmcp.core.errors import ConfigError

_API = "https://api.dropboxapi.com"
_CONTENT = "https://content.dropboxapi.com"


@register_store("dropbox")
class _DropboxStore(HttpBlobStoreBase):
    """Stores the dataset blob as a single file in Dropbox."""

    name = "dropbox"
    _LABEL = "Dropbox"

    def __init__(self, *, token: str, path: str, request_timeout: float = 30.0) -> None:
        super().__init__(request_timeout=request_timeout)
        self._token = token
        self._path = path
        self.identity: dict[str, str] = {"path": path}

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers={"Authorization": f"Bearer {self._token}", "User-Agent": "notesmcp/0.x"},
            timeout=self._timeout,
        )

    async def _probe(self, http: httpx.AsyncClient) -> httpx.Response:
        return await http.post(f"{_API}/2/users/get_current_account")

    def _check_probe(self, resp: httpx.Response) -> None:
        if resp.status_code == 401:
            raise ConfigError("dropbox auth failed")
        if resp.status_code != 200:
            raise self.failed("probe", resp)

    async def download(self) -> bytes | None:
        resp = await self.call(
            lambda http: http.post(
                f"{_CONTENT}/2/files/download",
                headers={"Dropbox-API-Arg": json.dumps({"path": self._path})},
            )
        )
        if resp.status_code == 409:
            return None  # path not found: the blob does not exist yet
        if resp.status_code == 200:
            return resp.content
        raise self.failed("download", resp)

    async def upload(self, data: bytes) -> None:
        arg = {"path": self._path, "mode": "overwrite"}
        resp = await self.call(
            lambda http: http.post(
                f"{_CONTENT}/2/files/upload",
                headers={
                    "Dropbox-API-Arg": json.dumps(arg),
                    "Content-Type": "application/octet-stream",
                },
                content=data,
            )
        )
        if resp.status_code != 200:
            raise self.failed("upload", resp)

    def describe(self) -> str:
        return f"dropbox:{self._path}"
