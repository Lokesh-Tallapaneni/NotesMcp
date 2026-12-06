from __future__ import annotations

import logging
from typing import Any, ClassVar

import httpx

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.todoist.com"
_SYNC_PATH = "/api/v1/sync"
_FULL_SYNC_TOKEN = "*"


class SyncTokenRejected(AdapterError):
    """Todoist answered 400 to an incremental sync: the stored sync token is no longer valid."""

    def __init__(self) -> None:
        super().__init__(backend="todoist", message="todoist rejected the stored sync token")


class TodoistClient(HttpClientBase):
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
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Send a request to the Todoist REST API.

        Used for non-sync endpoints like `/api/v1/tasks/{id}/close`. The
        legacy `sync()` helper remains the way to pull task lists.
        """
        return await self._request(method, path, json=json, params=params)

    async def sync(
        self,
        *,
        sync_token: str | None = None,
        resource_types: list[str] | None = None,
        commands: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """POST to the Todoist Sync endpoint; returns the full response body."""
        import json

        data: dict[str, Any] = {}
        if sync_token is not None:
            data["sync_token"] = sync_token
        if resource_types is not None:
            data["resource_types"] = json.dumps(resource_types)
        if commands is not None:
            data["commands"] = json.dumps(commands)
        # A 400 to an incremental sync means the token went stale; to "*" it is a real failure.
        status_map: dict[int, Exception] | None = None
        if sync_token not in (None, _FULL_SYNC_TOKEN):
            status_map = {400: SyncTokenRejected()}
        body = await self._json(
            "POST", _SYNC_PATH, what="the sync endpoint", data=data, status_map=status_map
        )
        if not isinstance(body, dict):
            raise AdapterError(
                backend=self._BACKEND,
                message="todoist returned non-object sync response",
            )
        return body


__all__ = ["SyncTokenRejected", "TodoistClient"]
