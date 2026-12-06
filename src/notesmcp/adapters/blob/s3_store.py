"""Amazon S3 implementation of the _BlobStore protocol (SigV4-signed)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx

from notesmcp.adapters.blob._http_store import HttpBlobStoreBase
from notesmcp.adapters.blob._registry import register_store
from notesmcp.adapters.blob._sigv4 import amz_datestamp, sign_request
from notesmcp.core.errors import ConfigError
from notesmcp.registry.builtins import check_s3_bucket, check_s3_region


@register_store("s3")
class _S3Store(HttpBlobStoreBase):
    """Stores the dataset blob as a single S3 object."""

    name = "s3"
    _LABEL = "S3"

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
        # The same checks the settings form runs, for values that arrive from the environment.
        try:
            check_s3_bucket(bucket)
        except ValueError:
            raise ConfigError(f"s3 bucket name is not valid: {bucket!r}") from None
        try:
            check_s3_region(region)
        except ValueError:
            raise ConfigError(
                f"s3 region is not valid: {region!r} (for example eu-west-1)"
            ) from None
        super().__init__(request_timeout=request_timeout)
        self._bucket = bucket
        self._key = key.lstrip("/")
        self._region = region
        self._access_key = access_key_id
        self._secret_key = secret_access_key
        self.identity: dict[str, str] = {"bucket": bucket, "key": self._key, "region": region}
        self._host = f"{bucket}.s3.{region}.amazonaws.com"
        self._url = f"https://{self._host}/{self._key}"

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout)

    async def _send(self, method: str, payload: bytes) -> httpx.Response:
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
        return await self.call(
            lambda http: http.request(
                method, self._url, headers=signed, content=payload if payload else None
            )
        )

    async def _probe(self, http: httpx.AsyncClient) -> httpx.Response:
        return await self._send("GET", b"")

    def _check_probe(self, resp: httpx.Response) -> None:
        if resp.status_code == 403:
            raise ConfigError("s3 auth failed (403 forbidden)")
        if resp.status_code not in (200, 404):
            raise self.failed("probe", resp)

    async def download(self) -> bytes | None:
        resp = await self._send("GET", b"")
        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            return resp.content
        raise self.failed("download", resp)

    async def upload(self, data: bytes) -> None:
        resp = await self._send("PUT", data)
        if resp.status_code not in (200, 201):
            raise self.failed("upload", resp)

    def describe(self) -> str:
        return f"s3:{self._bucket}/{self._key}"
