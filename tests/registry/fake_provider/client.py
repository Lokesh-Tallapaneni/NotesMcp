"""HTTP client for the fake Acme API, on the shared ``HttpClientBase``."""

from __future__ import annotations

from typing import Any, ClassVar

import httpx

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.core.errors import AdapterError, ConfigError

BASE_URL = "https://acme.example.test"


class AcmeClient(HttpClientBase):
    _BACKEND: ClassVar[str] = "acme"
    _DISPLAY_NAME: ClassVar[str] = "Acme Tasks"

    def __init__(self, *, token: str) -> None:
        super().__init__(base_url=BASE_URL, timeout=httpx.Timeout(10.0))
        self._token = token

    @property
    def ratelimit_remaining(self) -> int | None:
        return self._ratelimit_remaining

    def _build_auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def _probe_path(self) -> str:
        return "/v1/me"

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            raise ConfigError("acme auth failed")
        super()._interpret_probe_status(resp)

    async def list_tasks(self) -> list[dict[str, Any]]:
        body = await self._json("GET", "/v1/tasks", what="the task list")
        tasks = body.get("tasks") if isinstance(body, dict) else None
        if not isinstance(tasks, list):
            raise AdapterError(backend=self._BACKEND, message="task list is not a list")
        return [t for t in tasks if isinstance(t, dict)]

    async def post(self, path: str) -> None:
        resp = await self._request("POST", path)
        if resp.status_code >= 300:
            raise AdapterError(backend=self._BACKEND, message=f"{path} got {resp.status_code}")
