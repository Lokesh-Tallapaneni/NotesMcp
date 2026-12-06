"""Open, probe, close and error mapping shared by the HTTP blob stores (Dropbox, Drive, S3)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import ClassVar

import httpx

from notesmcp.adapters._http_base import retry_wait
from notesmcp.core.errors import AdapterError

BACKEND = "blob"
logger = logging.getLogger(__name__)


async def _retry_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


class HttpBlobStoreBase:
    """One HTTP client's lifecycle. A store supplies the client, the probe and its verbs.

    ``open`` builds the client and probes the service; a failed probe closes the client again, so
    a store that could not open never leaves a connection behind.
    """

    name: str = ""
    _LABEL: ClassVar[str] = ""

    def __init__(self, *, request_timeout: float) -> None:
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None

    def _new_client(self) -> httpx.AsyncClient:
        raise NotImplementedError

    async def _probe(self, http: httpx.AsyncClient) -> httpx.Response:
        raise NotImplementedError

    def _check_probe(self, resp: httpx.Response) -> None:
        """Raise ``ConfigError`` / ``AdapterError`` when the probe response is not acceptable."""
        raise NotImplementedError

    async def open(self) -> None:
        self._http = await asyncio.to_thread(self._new_client)  # TLS setup is CPU-bound
        try:
            resp = await self.call(lambda http: self._probe(http))
            self._check_probe(resp)
        except BaseException:
            await self.close()
            raise

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _require_http(self) -> httpx.AsyncClient:
        if self._http is None:
            raise AdapterError(backend=BACKEND, message="store not opened")
        return self._http

    async def call(
        self, send: Callable[[httpx.AsyncClient], Awaitable[httpx.Response]]
    ) -> httpx.Response:
        """Run one request; a transport failure becomes an ``AdapterError`` naming the service.

        Every blob request is idempotent (read, metadata, whole-object overwrite), so a 429 or
        5xx is sent again once, after its ``Retry-After``.
        """
        try:
            resp = await send(self._require_http())
            wait = retry_wait(resp, datetime.now(UTC))
            if wait is None:
                return resp
            logger.info(
                "blob_retry",
                extra={"store": self.name, "status": resp.status_code, "wait_s": wait},
            )
            await _retry_sleep(wait)
            return await send(self._require_http())
        except httpx.HTTPError as exc:
            raise AdapterError(
                backend=BACKEND, message=f"cannot reach {self._LABEL}: {type(exc).__name__}"
            ) from exc

    def failed(self, action: str, resp: httpx.Response) -> AdapterError:
        return AdapterError(
            backend=BACKEND,
            message=f"{self._LABEL.lower()} {action} failed: {resp.status_code}",
        )


__all__ = ["BACKEND", "HttpBlobStoreBase"]
