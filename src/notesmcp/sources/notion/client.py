from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any, ClassVar

import httpx

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.core.errors import AdapterError, ConfigError
from notesmcp.providers.kit import follow_cursor

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.notion.com"
_NOTION_VERSION = "2022-06-28"


class NotionClient(HttpClientBase):
    """Async httpx wrapper for the Notion API."""

    _BACKEND: ClassVar[str] = "notion"
    _DISPLAY_NAME: ClassVar[str] = "Notion"

    def __init__(self, *, token: str, database_id: str, request_timeout: float = 30.0) -> None:
        super().__init__(
            base_url=_BASE_URL,
            timeout=httpx.Timeout(10.0, read=request_timeout),
        )
        self._token = token
        self._database_id = database_id

    # HttpClientBase hooks ------------------------------------------------

    def _build_auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Notion-Version": _NOTION_VERSION,
            "Content-Type": "application/json",
            "User-Agent": "notesmcp/0.x",
        }

    def _probe_path(self) -> str:
        return f"/v1/databases/{self._database_id}"

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        if resp.status_code == 401:
            raise ConfigError("notion auth failed")
        if resp.status_code == 404:
            raise ConfigError("notion database not found or not shared with the integration")
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=self._BACKEND,
                message=f"notion upstream error: {resp.status_code}",
            )
        raise AdapterError(
            backend=self._BACKEND,
            message=f"unexpected probe status: {resp.status_code}",
        )

    def _record_rate_limit(self, resp: httpx.Response) -> None:
        # Notion sends Retry-After on 429; no remaining-count header.
        retry = resp.headers.get("Retry-After")
        if retry is not None:
            self._ratelimit_resets_at = retry
            self._ratelimit_reset_wallclock = self._reset_wallclock(retry)

    # Public verb helpers -------------------------------------------------

    async def get(self, path: str) -> httpx.Response:
        return await self._request("GET", path)

    async def post(self, path: str, *, json: Any) -> httpx.Response:
        return await self._request("POST", path, json=json)

    async def patch(self, path: str, *, json: Any) -> httpx.Response:
        return await self._request("PATCH", path, json=json)

    async def query_database(
        self, database_id: str, *, filter: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """POST /v1/databases/{id}/query, following cursor pagination (collects every page)."""
        results: list[dict[str, Any]] = []
        async for page in self.iter_database_pages(database_id, filter=filter):
            results.extend(page)
        return results

    async def iter_database_pages(
        self,
        database_id: str,
        *,
        filter: dict[str, Any] | None = None,
        sorts: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Yield one result page at a time so callers can store as they go."""

        async def fetch(cursor: str | None) -> tuple[list[dict[str, Any]], str | None]:
            body: dict[str, Any] = {"page_size": 100}
            if filter is not None:
                body["filter"] = filter
            if sorts is not None:
                body["sorts"] = sorts
            if cursor is not None:
                body["start_cursor"] = cursor
            payload = await self._json(
                "POST",
                f"/v1/databases/{database_id}/query",
                what="the database query",
                json=body,
                idempotent=True,  # a query only reads
            )
            if not payload.get("has_more"):
                return list(payload.get("results", [])), None
            following = payload.get("next_cursor")
            if following is None:
                raise AdapterError(
                    backend=self._BACKEND,
                    message="notion paginate: has_more=true but next_cursor=null",
                )
            return list(payload.get("results", [])), str(following)

        async for page in follow_cursor(fetch, backend=self._BACKEND, what="database query"):
            yield page


__all__ = ["NotionClient"]
