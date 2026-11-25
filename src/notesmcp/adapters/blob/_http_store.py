"""Open, probe, close and error mapping shared by the HTTP blob stores (Dropbox, Drive, S3)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import ClassVar

import httpx

from notesmcp.core.errors import AdapterError

BACKEND = "blob"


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
        """Run one request; a transport failure becomes an ``AdapterError`` naming the service."""
        try:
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
