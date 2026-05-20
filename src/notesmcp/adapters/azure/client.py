from __future__ import annotations

import base64
import contextlib
import logging
from typing import Any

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

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
        params: dict[str, Any] | None = None,
        content_type: str | None = None,
    ) -> httpx.Response:
        http = self._require_http()
        if self._ratelimit_remaining == 0:
            raise AdapterError(
                backend=_BACKEND,
                message=(
                    "azure rate limit exhausted; resets at "
                    f"{self._ratelimit_resets_at}"
                ),
            )
        q = dict(params or {})
        q.setdefault("api-version", _API_VERSION)
        headers: dict[str, str] = {}
        if content_type is not None:
            headers["Content-Type"] = content_type
        try:
            resp = await http.request(
                method, path, json=json, params=q, headers=headers
            )
        except httpx.HTTPError as e:
            raise AdapterError(
                backend=_BACKEND,
                message=f"cannot reach Azure DevOps: {type(e).__name__}",
            ) from e
        self._record_rate_limit(resp)
        if 500 <= resp.status_code < 600:
            raise AdapterError(
                backend=_BACKEND,
                message=f"azure upstream error: {resp.status_code}",
            )
        if resp.status_code == 429:
            raise AdapterError(
                backend=_BACKEND,
                message=(
                    "azure rate limit (429); resets at "
                    f"{self._ratelimit_resets_at}"
                ),
            )
        return resp

    async def get(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        return await self._request("GET", path, params=params)

    async def post_json(
        self, path: str, *, json: Any, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        return await self._request(
            "POST", path, json=json, params=params,
            content_type="application/json",
        )

    async def post_patch(
        self, path: str, *, ops: list[dict[str, Any]],
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """POST a JSON-Patch document (work-item create)."""
        return await self._request(
            "POST", path, json=ops, params=params,
            content_type="application/json-patch+json",
        )

    async def patch_json(
        self, path: str, *, json: Any, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        """PATCH with Content-Type: application/json (area node rename)."""
        return await self._request(
            "PATCH", path, json=json, params=params,
            content_type="application/json",
        )

    async def patch_json_patch(
        self, path: str, *, ops: list[dict[str, Any]],
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """PATCH a JSON-Patch document (work-item update)."""
        return await self._request(
            "PATCH", path, json=ops, params=params,
            content_type="application/json-patch+json",
        )

    async def wiql(self, query: str) -> list[int]:
        """Run a WIQL query, return work-item IDs."""
        resp = await self.post_json("/wit/wiql", json={"query": query})
        if resp.status_code != 200:
            raise AdapterError(
                backend=_BACKEND,
                message=f"WIQL query failed: {resp.status_code}",
            )
        body = resp.json()
        return [int(w["id"]) for w in body.get("workItems", [])]

    async def get_work_items(self, ids: list[int]) -> list[dict[str, Any]]:
        """Batch-fetch work items by id (chunks of 200, $expand=all)."""
        results: list[dict[str, Any]] = []
        for start in range(0, len(ids), 200):
            chunk = ids[start : start + 200]
            if not chunk:
                continue
            resp = await self.get(
                "/wit/workitems",
                params={
                    "ids": ",".join(str(i) for i in chunk),
                    "$expand": "all",
                },
            )
            if resp.status_code != 200:
                raise AdapterError(
                    backend=_BACKEND,
                    message=f"batch work-item fetch failed: {resp.status_code}",
                )
            results.extend(resp.json().get("value", []))
        return results
