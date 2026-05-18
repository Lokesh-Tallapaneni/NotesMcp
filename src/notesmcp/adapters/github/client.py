from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.github.com"
_API_VERSION = "2022-11-28"


class _GitHubClient:
    """Async httpx wrapper for the GitHub REST API."""

    def __init__(
        self,
        *,
        token: str,
        owner: str,
        repo: str,
        request_timeout: float = 30.0,
    ) -> None:
        self._token = token
        self._owner = owner
        self._repo = repo
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None
        self._ratelimit_remaining: int | None = None
        self._ratelimit_resets_at: str | None = None

    @property
    def owner(self) -> str:
        return self._owner

    @property
    def repo(self) -> str:
        return self._repo

    @property
    def ratelimit_remaining(self) -> int | None:
        return self._ratelimit_remaining

    @property
    def ratelimit_resets_at(self) -> str | None:
        return self._ratelimit_resets_at

    async def open(self) -> None:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": _API_VERSION,
            "User-Agent": "notesmcp/0.x",
        }
        self._http = httpx.AsyncClient(
            base_url=_BASE_URL, headers=headers, timeout=self._timeout
        )
        # Auth probe — verifies token reaches this repo
        try:
            resp = await self._http.get(f"/repos/{self._owner}/{self._repo}")
        except httpx.HTTPError as e:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend="github",
                message=f"cannot reach GitHub: {type(e).__name__}",
            ) from e
        self._record_rate_limit(resp)
        if resp.status_code in (401, 403):
            await self._http.aclose()
            self._http = None
            body = self._safe_json(resp)
            raise ConfigError(
                f"github auth failed: {body.get('message', resp.status_code)}"
            )
        if resp.status_code == 404:
            await self._http.aclose()
            self._http = None
            raise ConfigError(
                f"repository {self._owner}/{self._repo} not found or no access — "
                "check NOTESMCP_GITHUB_OWNER and NOTESMCP_GITHUB_REPO"
            )
        if resp.status_code >= 400:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend="github",
                message=f"auth probe got {resp.status_code}",
            )

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _require_http(self) -> httpx.AsyncClient:
        if self._http is None:
            raise AdapterError(backend="github", message="client not opened")
        return self._http

    def _record_rate_limit(self, resp: httpx.Response) -> None:
        if "X-RateLimit-Remaining" in resp.headers:
            self._ratelimit_remaining = int(resp.headers["X-RateLimit-Remaining"])
        if "X-RateLimit-Reset" in resp.headers:
            ts = int(resp.headers["X-RateLimit-Reset"])
            self._ratelimit_resets_at = datetime.fromtimestamp(ts, tz=UTC).isoformat()
        if (
            self._ratelimit_remaining is not None
            and 100 < self._ratelimit_remaining <= 200
        ):
            logger.warning(
                "github rate limit getting low",
                extra={
                    "remaining": self._ratelimit_remaining,
                    "resets_at": self._ratelimit_resets_at,
                },
            )

    @staticmethod
    def _safe_json(resp: httpx.Response) -> dict[str, Any]:
        try:
            data = resp.json()
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
        return {}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        http = self._require_http()
        if self._ratelimit_remaining == 0:
            raise AdapterError(
                backend="github",
                message=(
                    "github rate limit exhausted; resets at "
                    f"{self._ratelimit_resets_at}"
                ),
            )
        try:
            resp = await http.request(
                method, path, json=json, params=params, headers=headers
            )
        except httpx.HTTPError as e:
            raise AdapterError(
                backend="github",
                message=f"cannot reach GitHub: {type(e).__name__}",
            ) from e
        self._record_rate_limit(resp)
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend="github",
                message=f"GitHub upstream error: {resp.status_code}",
            )
        if resp.status_code == 429:
            raise AdapterError(
                backend="github",
                message=(
                    "github rate limit (429); resets at "
                    f"{self._ratelimit_resets_at}"
                ),
            )
        return resp

    async def get(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        return await self._request("GET", path, params=params, headers=headers)

    async def post(self, path: str, *, json: dict[str, Any]) -> httpx.Response:
        return await self._request("POST", path, json=json)

    async def patch(self, path: str, *, json: dict[str, Any]) -> httpx.Response:
        return await self._request("PATCH", path, json=json)

    async def delete(self, path: str) -> httpx.Response:
        return await self._request("DELETE", path)
