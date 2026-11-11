"""Amazon S3 implementation of the _BlobStore protocol (SigV4-signed)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from notesmcp.adapters.blob._registry import register_store
from notesmcp.adapters.blob._sigv4 import amz_datestamp, sign_request
from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BACKEND = "blob"


@register_store("s3")
class _S3Store:
    """Stores the dataset blob as a single S3 object."""

    name = "s3"

    def __init__(
        self,
        *,
        bucket: str,
        key: str,
        region: str,
        access_key_id: str,
        secret_access_key: str,
        request_timeout: float = 30.0,
    ) -> None:
        self._bucket = bucket
        self._key = key.lstrip("/")
        self._region = region
        self._access_key = access_key_id
        self._secret_key = secret_access_key
        self.identity: dict[str, str] = {
            "bucket": bucket,
            "key": self._key,
            "region": region,
        }
        self._host = f"{bucket}.s3.{region}.amazonaws.com"
        self._url = f"https://{self._host}/{self._key}"
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None

    async def open(self) -> None:
        self._http = httpx.AsyncClient(timeout=self._timeout)
        try:
            resp = await self._send("GET", b"")
        except BaseException:
            await self.close()
            raise
        if resp.status_code == 403:
            await self.close()
            raise ConfigError("s3 auth failed (403 forbidden)")
        if resp.status_code not in (200, 404):
            await self.close()
            raise AdapterError(
                backend=_BACKEND,
                message=f"s3 probe failed: {resp.status_code}",
            )

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _require_http(self) -> httpx.AsyncClient:
        if self._http is None:
            raise AdapterError(backend=_BACKEND, message="store not opened")
        return self._http

    async def _send(self, method: str, payload: bytes) -> httpx.Response:
        http = self._require_http()
        signed = sign_request(
            method=method,
            path=f"/{self._key}",
            region=self._region,
            service="s3",
            access_key=self._access_key,
            secret_key=self._secret_key,
            headers={"Host": self._host},
            payload=payload,
            amz_date=amz_datestamp(datetime.now(UTC)),
        )
        try:
            return await http.request(
                method,
                self._url,
                headers=signed,
                content=payload if payload else None,
            )
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach S3: {type(e).__name__}",
            ) from e

    async def download(self) -> bytes | None:
        resp = await self._send("GET", b"")
        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            return resp.content
        raise AdapterError(backend=_BACKEND, message=f"s3 download failed: {resp.status_code}")

    async def upload(self, data: bytes) -> None:
        resp = await self._send("PUT", data)
        if resp.status_code not in (200, 201):
            raise AdapterError(backend=_BACKEND, message=f"s3 upload failed: {resp.status_code}")

    def describe(self) -> str:
        return f"s3:{self._bucket}/{self._key}"
