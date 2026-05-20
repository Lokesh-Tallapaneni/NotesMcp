from __future__ import annotations

import base64
import contextlib
import logging

import httpx

from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_API_VERSION = "7.1"
_BACKEND = "azure"


class _AzureClient:
    """Async httpx wrapper for the Azure DevOps REST API 7.1."""

    def __init__(
        self,
        *,
        org: str,
        project: str,
        token: str,
        request_timeout: float = 30.0,
    ) -> None:
        self._org = org
        self._project = project
        self._token = token
        self._base_url = f"https://dev.azure.com/{org}/{project}/_apis"
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None
        self._ratelimit_remaining: int | None = None
        self._ratelimit_resets_at: str | None = None

    @property
    def org(self) -> str:
        return self._org

    @property
    def project(self) -> str:
        return self._project

    @property
    def ratelimit_remaining(self) -> int | None:
        return self._ratelimit_remaining

    @property
    def ratelimit_resets_at(self) -> str | None:
        return self._ratelimit_resets_at

    async def open(self) -> None:
        # Azure DevOps PAT auth: HTTP Basic with empty username.
        basic = base64.b64encode(f":{self._token}".encode()).decode("ascii")
        headers = {
            "Authorization": f"Basic {basic}",
            "Accept": "application/json",
            "User-Agent": "notesmcp/0.x",
        }
        self._http = httpx.AsyncClient(
            base_url=self._base_url, headers=headers, timeout=self._timeout
        )
        try:
            resp = await self._http.get(
                "/wit/fields", params={"api-version": _API_VERSION}
            )
        except httpx.HTTPError as e:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Azure DevOps: {type(e).__name__}",
            ) from e
        if resp.status_code in (401, 403):
            await self._http.aclose()
            self._http = None
            raise ConfigError("azure auth failed")
        if resp.status_code == 404:
            await self._http.aclose()
            self._http = None
            raise ConfigError(
                f"azure org/project not found: {self._org}/{self._project}"
            )
        if resp.status_code != 200:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"unexpected probe status: {resp.status_code}",
            )
        self._record_rate_limit(resp)

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _require_http(self) -> httpx.AsyncClient:
        if self._http is None:
            raise AdapterError(backend=_BACKEND, message="client not opened")
        return self._http

    def _record_rate_limit(self, resp: httpx.Response) -> None:
        rem = resp.headers.get("X-RateLimit-Remaining")
        if rem is not None:
            with contextlib.suppress(ValueError):
                self._ratelimit_remaining = int(rem)
        reset = resp.headers.get("X-RateLimit-Reset")
        if reset is not None:
            self._ratelimit_resets_at = reset
