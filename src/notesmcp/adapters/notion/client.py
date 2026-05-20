from __future__ import annotations

import logging
from typing import Any

import httpx

from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.notion.com"
_NOTION_VERSION = "2022-06-28"
_BACKEND = "notion"


class _NotionClient:
    """Async httpx wrapper for the Notion API."""

    def __init__(
        self, *, token: str, database_id: str, request_timeout: float = 30.0
    ) -> None:
        self._token = token
        self._database_id = database_id
        self._timeout = httpx.Timeout(10.0, read=request_timeout)
        self._http: httpx.AsyncClient | None = None
        self._ratelimit_remaining: int | None = None
        self._ratelimit_resets_at: str | None = None

    @property
    def database_id(self) -> str:
        return self._database_id

    @property
    def ratelimit_remaining(self) -> int | None:
        return self._ratelimit_remaining

    @property
    def ratelimit_resets_at(self) -> str | None:
        return self._ratelimit_resets_at

    async def open(self) -> None:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Notion-Version": _NOTION_VERSION,
            "Content-Type": "application/json",
            "User-Agent": "notesmcp/0.x",
        }
        self._http = httpx.AsyncClient(
            base_url=_BASE_URL, headers=headers, timeout=self._timeout
        )
        try:
            resp = await self._http.get(f"/v1/databases/{self._database_id}")
        except httpx.HTTPError as e:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Notion: {type(e).__name__}",
            ) from e
        if resp.status_code == 401:
            await self._http.aclose()
            self._http = None
            raise ConfigError("notion auth failed")
        if resp.status_code == 404:
            await self._http.aclose()
            self._http = None
            raise ConfigError(
                "notion database not found or not shared with the integration"
            )
        if 500 <= resp.status_code < 600:
            await self._http.aclose()
            self._http = None
            raise AdapterError(
                backend=_BACKEND,
                message=f"notion upstream error: {resp.status_code}",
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
        # Notion sends Retry-After on 429; no remaining-count header.
        retry = resp.headers.get("Retry-After")
        if retry is not None:
            self._ratelimit_resets_at = retry

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
    ) -> httpx.Response:
        http = self._require_http()
        try:
            resp = await http.request(method, path, json=json)
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Notion: {type(e).__name__}",
            ) from e
        self._record_rate_limit(resp)
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=_BACKEND,
                message=f"notion upstream error: {resp.status_code}",
            )
        if resp.status_code == 429:
            raise AdapterError(
                backend=_BACKEND,
                message=(
                    "notion rate limit (429); retry after "
                    f"{self._ratelimit_resets_at}"
                ),
            )
        return resp

    async def get(self, path: str) -> httpx.Response:
        return await self._request("GET", path)

    async def post(self, path: str, *, json: Any) -> httpx.Response:
        return await self._request("POST", path, json=json)

    async def patch(self, path: str, *, json: Any) -> httpx.Response:
        return await self._request("PATCH", path, json=json)

    async def query_database(
        self, database_id: str, *, filter: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """POST /v1/databases/{id}/query, following cursor pagination."""
        results: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            body: dict[str, Any] = {"page_size": 100}
            if filter is not None:
                body["filter"] = filter
            if cursor is not None:
                body["start_cursor"] = cursor
            resp = await self.post(
                f"/v1/databases/{database_id}/query", json=body
            )
            if resp.status_code != 200:
                raise AdapterError(
                    backend=_BACKEND,
                    message=f"database query failed: {resp.status_code}",
                )
            payload = resp.json()
            results.extend(payload.get("results", []))
            if not payload.get("has_more"):
                break
            cursor = payload.get("next_cursor")
            if cursor is None:
                break
        return results
