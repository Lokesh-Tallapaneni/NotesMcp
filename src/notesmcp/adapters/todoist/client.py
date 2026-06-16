from __future__ import annotations

import contextlib
import logging
from typing import Any

import httpx

from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.todoist.com"
_SYNC_PATH = "/api/v1/sync"
_BACKEND = "todoist"


class _TodoistClient:
    """Async httpx wrapper for the Todoist Sync API (v1)."""

    def __init__(self, *, token: str, request_timeout: float = 30.0) -> None:
        self._token = token
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None
        self._ratelimit_remaining: int | None = None
        self._ratelimit_resets_at: str | None = None

    @property
    def ratelimit_remaining(self) -> int | None:
        return self._ratelimit_remaining

    @property
    def ratelimit_resets_at(self) -> str | None:
        return self._ratelimit_resets_at

    async def open(self) -> None:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "User-Agent": "notesmcp/0.x",
        }
        self._http = httpx.AsyncClient(base_url=_BASE_URL, headers=headers, timeout=self._timeout)
        # Auth probe: minimal sync call.
        try:
            resp = await self._http.post(
                _SYNC_PATH,
                data={"sync_token": "*", "resource_types": '["user"]'},
            )
        except httpx.HTTPError as e:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Todoist: {type(e).__name__}",
            ) from e
        if resp.status_code in (401, 403):
            await self._http.aclose()
            self._http = None
            raise ConfigError("todoist auth failed")
        if 500 <= resp.status_code < 600:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist upstream error: {resp.status_code}",
            )
        if resp.status_code != 200:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"unexpected probe status: {resp.status_code}",
            )
        self._record_rate_limit(resp)
        logger.info(
            "todoist client open ok",
            extra={"ratelimit_remaining": self._ratelimit_remaining},
        )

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
        if self._ratelimit_remaining is not None and 0 < self._ratelimit_remaining <= 20:
            logger.warning(
                "todoist rate limit low",
                extra={"remaining": self._ratelimit_remaining},
            )

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
    ) -> httpx.Response:
        """Send a request to the Todoist REST API.

        Used for non-sync endpoints like `/api/v1/tasks/{id}/close`. The
        legacy `sync()` helper above remains the way to pull task lists.
        """
        http = self._require_http()
        if self._ratelimit_remaining == 0:
            raise AdapterError(
                backend=_BACKEND,
                message=(f"todoist rate limit exhausted; resets at {self._ratelimit_resets_at}"),
            )
        try:
            resp = await http.request(method, path, json=json)
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Todoist: {type(e).__name__}",
            ) from e
        self._record_rate_limit(resp)
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist upstream error: {resp.status_code}",
            )
        if resp.status_code == 429:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist rate limit (429); resets at {self._ratelimit_resets_at}",
            )
        return resp

    async def sync(
        self,
        *,
        sync_token: str | None = None,
        resource_types: list[str] | None = None,
        commands: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """POST to the Todoist Sync endpoint; returns the full response body."""
        import json

        http = self._require_http()
        if self._ratelimit_remaining == 0:
            raise AdapterError(
                backend=_BACKEND,
                message=(f"todoist rate limit exhausted; resets at {self._ratelimit_resets_at}"),
            )
        data: dict[str, Any] = {}
        if sync_token is not None:
            data["sync_token"] = sync_token
        if resource_types is not None:
            data["resource_types"] = json.dumps(resource_types)
        if commands is not None:
            data["commands"] = json.dumps(commands)
        try:
            resp = await http.post(_SYNC_PATH, data=data)
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Todoist: {type(e).__name__}",
            ) from e
        self._record_rate_limit(resp)
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist upstream error: {resp.status_code}",
            )
        if resp.status_code == 429:
            raise AdapterError(
                backend=_BACKEND,
                message=f"todoist rate limit (429); resets at {self._ratelimit_resets_at}",
            )
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"unexpected sync status: {resp.status_code}",
            )
        body = resp.json()
        if not isinstance(body, dict):
            raise AdapterError(
                backend=_BACKEND,
                message="todoist returned non-object sync response",
            )
        return body
