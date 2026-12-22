from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar, Final

import httpx

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.adapters.http_errors import safe_json_dict
from notesmcp.core.clock import Clock, utc_now
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.providers.kit import follow_cursor

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.github.com"
_API_VERSION = "2022-11-28"
_RATE_LIMIT_WARN_LO: Final[int] = 100
_RATE_LIMIT_WARN_HI: Final[int] = 200


def github_auth_headers(token: str) -> dict[str, str]:
    """The headers every GitHub REST call carries (shared by the adapter client and the source)."""
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": _API_VERSION,
        "User-Agent": "notesmcp/0.x",
    }


class GitHubClient(HttpClientBase):
    """Async httpx wrapper for the GitHub REST API."""

    _BACKEND: ClassVar[str] = "github"
    _DISPLAY_NAME: ClassVar[str] = "GitHub"
    # GitHubSource.health_check checks the token; requests open the client without a probe.
    _PROBE_ON_OPEN: ClassVar[bool] = False

    def __init__(
        self,
        *,
        token: str,
        request_timeout: float = 30.0,
        clock: Clock = utc_now,
    ) -> None:
        super().__init__(
            base_url=_BASE_URL,
            timeout=httpx.Timeout(10.0, read=request_timeout),
            clock=clock,
        )
        self._token = token

    # HttpClientBase hooks ------------------------------------------------

    def _build_auth_headers(self) -> dict[str, str]:
        return github_auth_headers(self._token)

    def _probe_path(self) -> str:
        return "/user"

    def _parse_rate_limit_reset(self, raw: str) -> str:
        reset = self._reset_wallclock(raw)
        return reset.isoformat() if reset is not None else raw

    def _reset_wallclock(self, raw: str) -> datetime | None:
        try:
            return datetime.fromtimestamp(int(raw), tz=UTC)
        except (ValueError, OverflowError, OSError):
            return None

    def _is_rate_limit_refusal(self, resp: httpx.Response) -> bool:
        # A secondary rate limit is a 403 with Retry-After (or with no requests left).
        if resp.status_code == 403 and (
            "Retry-After" in resp.headers or resp.headers.get("X-RateLimit-Remaining") == "0"
        ):
            return True
        return super()._is_rate_limit_refusal(resp)

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            body = safe_json_dict(resp)
            logger.warning(
                "github_auth_failed",
                extra={"status": resp.status_code, "upstream_message": body.get("message")},
            )
            raise ConfigError(f"github auth failed ({resp.status_code})")
        if resp.status_code >= 400:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"auth probe got {resp.status_code}",
            )

    def _warn_if_rate_limit_low(self) -> None:
        if (
            self._ratelimit_remaining is not None
            and _RATE_LIMIT_WARN_LO < self._ratelimit_remaining <= _RATE_LIMIT_WARN_HI
        ):
            logger.warning(
                "github rate limit getting low",
                extra={
                    "remaining": self._ratelimit_remaining,
                    "resets_at": self._ratelimit_resets_at,
                },
            )

    # Public verb helpers -------------------------------------------------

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

    async def list_page(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> tuple[list[Any], str | None]:
        """One page of a list endpoint and its ``Link: rel="next"`` URL, if any."""
        resp = await self._request("GET", path, params=params)
        body = self.parse_json(resp, what=path)
        if not isinstance(body, list):
            raise AdapterError(backend=self._BACKEND, message=f"expected list response from {path}")
        return body, parse_next_link(resp.headers.get("Link"))

    async def iter_pages(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> AsyncIterator[list[Any]]:
        """Yield one page at a time, following ``Link: rel="next"`` (nothing is accumulated)."""

        async def fetch(next_url: str | None) -> tuple[list[Any], str | None]:
            # The first page is ``path``; a follow-up URL already carries the query.
            if next_url is None:
                return await self.list_page(path, params=params)
            return await self.list_page(next_url)

        async for page in follow_cursor(fetch, backend=self._BACKEND, what="list"):
            yield page

    async def get_paginated(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        per_page: int = 100,
    ) -> list[Any]:
        """Every page of a list endpoint, in order."""
        q = dict(params or {})
        q.setdefault("per_page", per_page)
        results: list[Any] = []
        async for page in self.iter_pages(path, params=q):
            results.extend(page)
        return results

    async def get_with_etag(
        self,
        path: str,
        *,
        etag: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> tuple[int, str | None, Any]:
        """Conditional GET. Returns (status, new_etag, body); on 304 the body is None."""
        headers: dict[str, str] = {}
        if etag:
            headers["If-None-Match"] = etag
        resp = await self._request("GET", path, params=params, headers=headers)
        if resp.status_code == 304:
            return 304, etag, None
        return 200, resp.headers.get("ETag"), self.parse_json(resp, what=path)


def parse_next_link(header: str | None) -> str | None:
    """Extract the rel="next" URL from a GitHub Link header, or None."""
    if not header:
        return None
    for part in header.split(","):
        segs = part.strip().split(";")
        if len(segs) < 2:
            continue
        url_seg = segs[0].strip()
        if not (url_seg.startswith("<") and url_seg.endswith(">")):
            continue
        url = url_seg[1:-1]
        for attr in segs[1:]:
            if attr.strip() == 'rel="next"':
                return url
    return None


__all__ = ["GitHubClient", "github_auth_headers", "parse_next_link"]
