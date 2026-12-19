"""Amazon S3 implementation of the BlobStore protocol (SigV4-signed)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import quote

import httpx

from notesmcp.adapters.blob.http_store import HttpBlobStoreBase
from notesmcp.adapters.blob.store import BlobStat
from notesmcp.core.errors import ConfigError
from notesmcp.sources.blob._sigv4 import amz_datestamp, sign_request
from notesmcp.sources.blob.spec import check_s3_bucket, check_s3_region


class S3Store(HttpBlobStoreBase):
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
        session_token: str | None = None,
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
        self._session_token = session_token or None
        self.identity: dict[str, str] = {"bucket": bucket, "key": self._key, "region": region}
        # A dotted bucket name breaks the TLS wildcard of a virtual-hosted name: use the path.
        if "." in bucket:
            self._host = f"s3.{region}.amazonaws.com"
            self._path = f"/{bucket}/{self._key}"
        else:
            self._host = f"{bucket}.s3.{region}.amazonaws.com"
            self._path = f"/{self._key}"
        # The request carries the exact encoding the signature covers.
        self._url = f"https://{self._host}{quote(self._path, safe='/~')}"

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout)

    async def _send(self, method: str, payload: bytes) -> httpx.Response:
        extra = {"x-amz-security-token": self._session_token} if self._session_token else {}
        signed = sign_request(
            method=method,
            path=self._path,
            region=self._region,
            service="s3",
            access_key=self._access_key,
            secret_key=self._secret_key,
            headers={"Host": self._host, **extra},
            payload=payload,
            amz_date=amz_datestamp(datetime.now(UTC)),
        )
        headers = {**extra, **signed}
        return await self.call(
            lambda http: http.request(
                method, self._url, headers=headers, content=payload if payload else None
            )
        )

    async def _probe(self, http: httpx.AsyncClient) -> httpx.Response:
        resp = await self._send("HEAD", b"")
        # A HEAD answer has no body; a refused GET is small and names S3's reason.
        return await self._send("GET", b"") if resp.status_code == 403 else resp

    def _check_probe(self, resp: httpx.Response) -> None:
        if resp.status_code == 403:
            raise ConfigError(_refusal_message(resp))
        if resp.status_code not in (200, 404):
            raise self.failed("probe", resp)

    async def download(self) -> bytes | None:
        resp = await self._send("GET", b"")
        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            return resp.content
        raise self.failed("download", resp)

    async def stat(self) -> BlobStat | None:
        resp = await self._send("HEAD", b"")
        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            return BlobStat(
                size=int(resp.headers.get("Content-Length") or 0),
                revision=resp.headers.get("ETag") or "",
            )
        raise self.failed("head", resp)

    async def upload(self, data: bytes) -> None:
        resp = await self._send("PUT", data)
        if resp.status_code not in (200, 201):
            raise self.failed("upload", resp)

    def describe(self) -> str:
        return f"s3:{self._bucket}/{self._key}"


_ERROR_CODE = re.compile(r"<Code>([^<]+)</Code>")


def _refusal_message(resp: httpx.Response) -> str:
    """Why S3 refused: a permission it lacks, or keys it does not accept."""
    match = _ERROR_CODE.search(resp.text)
    code = match.group(1) if match else "Forbidden"
    if code == "AccessDenied":
        return (
            "s3 access denied (403 AccessDenied): the key needs s3:GetObject on the object, and "
            "s3:ListBucket on the bucket if the file may not exist yet (without it S3 answers a "
            "missing file with access denied)"
        )
    return f"s3 auth failed (403 {code}): check the access key, secret key, session token, region"


__all__ = ["S3Store"]
