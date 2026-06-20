from __future__ import annotations

import logging
from typing import Any, ClassVar

import httpx

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.todoist.com"
_SYNC_PATH = "/api/v1/sync"


class _TodoistClient(HttpClientBase):
    """Async httpx wrapper for the Todoist Sync API (v1)."""

    _BACKEND: ClassVar[str] = "todoist"
    _DISPLAY_NAME: ClassVar[str] = "Todoist"

    def __init__(self, *, token: str, request_timeout: float = 30.0) -> None:
        super().__init__(
            base_url=_BASE_URL,
            timeout=httpx.Timeout(10.0, read=request_timeout),
        )
        self._token = token

    @property
    def ratelimit_remaining(self) -> int | None:
        return self._ratelimit_remaining

    @property
    def ratelimit_resets_at(self) -> str | None:
        return self._ratelimit_resets_at

    # HttpClientBase hooks ------------------------------------------------

    def _build_auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "User-Agent": "notesmcp/0.x",
        }

    def _probe_path(self) -> str:
        return _SYNC_PATH

    def _probe_method(self) -> str:
        return "POST"

    def _probe_data(self) -> dict[str, Any] | None:
        return {"sync_token": "*", "resource_types": '["user"]'}

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            raise ConfigError("todoist auth failed")
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"todoist upstream error: {resp.status_code}",
            )
        raise AdapterError(
            backend=self._BACKEND,
            message=f"unexpected probe status: {resp.status_code}",
        )

    def _warn_if_rate_limit_low(self) -> None:
        if self._ratelimit_remaining is not None and 0 < self._ratelimit_remaining <= 20:
            logger.warning(
                "todoist rate limit low",
                extra={"remaining": self._ratelimit_remaining},
            )

    async def open(self) -> None:
        await super().open()
        logger.info(
            "todoist client open ok",
            extra={"ratelimit_remaining": self._ratelimit_remaining},
        )

    # Public helpers ------------------------------------------------------

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
    ) -> httpx.Response:
        """Send a request to the Todoist REST API.

        Used for non-sync endpoints like `/api/v1/tasks/{id}/close`. The
        legacy `sync()` helper remains the way to pull task lists.
        """
        return await self._request(method, path, json=json)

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
                backend=self._BACKEND,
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
                backend=self._BACKEND,
                message=f"cannot reach Todoist: {type(e).__name__}",
            ) from e
        self._record_rate_limit(resp)
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"todoist upstream error: {resp.status_code}",
            )
        if resp.status_code == 429:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"todoist rate limit (429); resets at {self._ratelimit_resets_at}",
            )
        if resp.status_code != 200:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"unexpected sync status: {resp.status_code}",
            )
        body = resp.json()
        if not isinstance(body, dict):
            raise AdapterError(
                backend=self._BACKEND,
                message="todoist returned non-object sync response",
            )
        return body
