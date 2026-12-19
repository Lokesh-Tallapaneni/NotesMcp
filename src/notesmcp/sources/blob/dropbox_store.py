"""Dropbox implementation of the BlobStore protocol."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime

import httpx

from notesmcp.adapters.blob.http_store import BACKEND, HttpBlobStoreBase
from notesmcp.adapters.blob.store import BlobStat
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.sources.blob._oauth import RefreshTokenAuth

_API = "https://api.dropboxapi.com"
_CONTENT = "https://content.dropboxapi.com"


class DropboxStore(HttpBlobStoreBase):
    """Stores the dataset blob as a single file in Dropbox."""

    name = "dropbox"
    _LABEL = "Dropbox"

    def __init__(
        self,
        *,
        app_key: str,
        app_secret: str,
        refresh_token: str,
        path: str,
        request_timeout: float = 30.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(request_timeout=request_timeout)
        self._auth = RefreshTokenAuth(
            label="dropbox",
            token_url=f"{_API}/oauth2/token",
            client_id=app_key,
            client_secret=app_secret,
            refresh_token=refresh_token,
            client_names="app key or app secret",
            clock=clock,
        )
        self._path = path
        self.identity: dict[str, str] = {"path": path}

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            auth=self._auth, headers={"User-Agent": "notesmcp/0.x"}, timeout=self._timeout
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
        if resp.status_code == 200:
            return resp.content
        if resp.status_code == 409:
            summary = _error_summary(resp)
            if summary.startswith("path/not_found"):
                return None  # the blob does not exist yet
            raise AdapterError(
                backend=BACKEND, message=f"dropbox download failed: 409 {summary or 'no detail'}"
            )
        raise self.failed("download", resp)

    async def stat(self) -> BlobStat | None:
        resp = await self.call(
            lambda http: http.post(f"{_API}/2/files/get_metadata", json={"path": self._path})
        )
        if resp.status_code == 200:
            meta = resp.json()
            return BlobStat(size=int(meta.get("size") or 0), revision=str(meta.get("rev") or ""))
        if resp.status_code == 409 and _error_summary(resp).startswith("path/not_found"):
            return None
        raise self.failed("metadata", resp)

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


def _error_summary(resp: httpx.Response) -> str:
    """Dropbox's ``error_summary`` (e.g. ``path/not_found/..``), or "" when the body has none."""
    try:
        body = resp.json()
    except ValueError:
        return ""
    summary = body.get("error_summary") if isinstance(body, dict) else None
    return summary if isinstance(summary, str) else ""


__all__ = ["DropboxStore"]
