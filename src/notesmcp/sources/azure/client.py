from __future__ import annotations

import base64
import logging
from collections.abc import AsyncIterator
from typing import Any, ClassVar

import httpx

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.core.clock import Clock, utc_now
from notesmcp.core.errors import AdapterError, ConfigError

logger = logging.getLogger(__name__)

_API_VERSION = "7.1"
_RECYCLE_BIN_API_VERSION = "7.1-preview.2"
# Attachments are user files of any type, so only they may answer 2xx with HTML.
_ATTACHMENTS_PATH = "/wit/attachments/"
_SIGN_IN_HINT = "the personal access token is expired, revoked or lacks access"


def _is_sign_in_page(resp: httpx.Response) -> bool:
    """Azure answers a dead PAT with 203 (or 2xx HTML): a sign-in page, not data."""
    if resp.status_code == 203:
        return True
    content_type = resp.headers.get("Content-Type", "")
    return 200 <= resp.status_code < 300 and "text/html" in content_type.lower()


class AzureClient(HttpClientBase):
    """Async httpx wrapper for the Azure DevOps REST API 7.1."""

    _BACKEND: ClassVar[str] = "azure"
    _DISPLAY_NAME: ClassVar[str] = "Azure DevOps"

    def __init__(
        self,
        *,
        org: str,
        project: str,
        token: str,
        request_timeout: float = 30.0,
        clock: Clock = utc_now,
    ) -> None:
        super().__init__(
            base_url=f"https://dev.azure.com/{org}/{project}/_apis",
            timeout=httpx.Timeout(10.0, read=request_timeout),
            clock=clock,
        )
        self._org = org
        self._project = project
        self._token = token

    @property
    def org(self) -> str:
        return self._org

    @property
    def project(self) -> str:
        return self._project

    # HttpClientBase hooks ------------------------------------------------

    def _build_auth_headers(self) -> dict[str, str]:
        # Azure DevOps PAT auth: HTTP Basic with empty username.
        basic = base64.b64encode(f":{self._token}".encode()).decode("ascii")
        return {
            "Authorization": f"Basic {basic}",
            "Accept": "application/json",
            "User-Agent": "notesmcp/0.x",
        }

    def _probe_path(self) -> str:
        return "/wit/fields"

    def _probe_params(self) -> dict[str, Any] | None:
        return {"api-version": _API_VERSION}

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        if _is_sign_in_page(resp):
            raise ConfigError(f"azure auth failed: {_SIGN_IN_HINT}")
        if resp.status_code in (401, 403):
            raise ConfigError("azure auth failed")
        if resp.status_code == 404:
            logger.warning(
                "azure_project_not_found", extra={"org": self._org, "project": self._project}
            )
            raise ConfigError(
                "azure org/project not found — check NOTESMCP_AZURE_ORG and NOTESMCP_AZURE_PROJECT"
            )
        raise AdapterError(
            backend=self._BACKEND,
            message=f"unexpected probe status: {resp.status_code}",
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
        data: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        content_type: str | None = None,
        idempotent: bool | None = None,
    ) -> httpx.Response:
        q = dict(params or {})
        q.setdefault("api-version", _API_VERSION)
        resp = await super()._request(
            method,
            path,
            json=json,
            data=data,
            params=q,
            headers=headers,
            content_type=content_type,
            idempotent=idempotent,
        )
        if not path.startswith(_ATTACHMENTS_PATH) and _is_sign_in_page(resp):
            raise AdapterError(
                backend=self._BACKEND,
                message=f"azure answered {resp.status_code} with a sign-in page: {_SIGN_IN_HINT}",
            )
        return resp

    # Public verb helpers -------------------------------------------------

    async def get(self, path: str, *, params: dict[str, Any] | None = None) -> httpx.Response:
        return await self._request("GET", path, params=params)

    async def download_attachment(self, attachment_id: str, *, max_bytes: int) -> tuple[bytes, str]:
        """An attachment's bytes and content type; the id must already be validated."""
        return await self.download(
            f"{_ATTACHMENTS_PATH}{attachment_id}",
            max_bytes=max_bytes,
            what="azure attachment fetch",
            params={"api-version": _API_VERSION},
        )

    async def post_json(
        self, path: str, *, json: Any, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        return await self._request(
            "POST",
            path,
            json=json,
            params=params,
            content_type="application/json",
        )

    async def post_patch(
        self,
        path: str,
        *,
        ops: list[dict[str, Any]],
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """POST a JSON-Patch document (work-item create)."""
        return await self._request(
            "POST",
            path,
            json=ops,
            params=params,
            content_type="application/json-patch+json",
        )

    async def patch_json(
        self, path: str, *, json: Any, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        """PATCH with Content-Type: application/json (area node rename)."""
        return await self._request(
            "PATCH",
            path,
            json=json,
            params=params,
            content_type="application/json",
        )

    async def patch_json_patch(
        self,
        path: str,
        *,
        ops: list[dict[str, Any]],
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """PATCH a JSON-Patch document (work-item update)."""
        return await self._request(
            "PATCH",
            path,
            json=ops,
            params=params,
            content_type="application/json-patch+json",
        )

    async def wiql(
        self, query: str, *, top: int | None = None, time_precision: bool = False
    ) -> list[int]:
        """Run a WIQL query, return work-item IDs (at most ``top`` when given).

        Azure rejects queries that match more than 20,000 items, so callers bound the result with
        ``$top`` and walk the project in ChangedDate order instead. ``time_precision`` makes a
        date-time comparison use the time too; without it Azure compares the day only.
        """
        ids, _ = await self.wiql_as_of(query, top=top, time_precision=time_precision)
        return ids

    async def wiql_as_of(
        self, query: str, *, top: int | None = None, time_precision: bool = False
    ) -> tuple[list[int], str | None]:
        """``wiql`` plus the response's ``asOf``: the instant the result order was taken at."""
        params: dict[str, Any] = {}
        if top is not None:
            params["$top"] = top
        if time_precision:
            params["timePrecision"] = "true"
        body = await self._json(
            "POST",
            "/wit/wiql",
            what="the WIQL query",
            json={"query": query},
            content_type="application/json",
            params=params or None,
            idempotent=True,  # a query only reads
        )
        as_of = body.get("asOf")
        ids = [int(w["id"]) for w in body.get("workItems", [])]
        return ids, as_of if isinstance(as_of, str) else None

    async def recycle_bin_ids(self) -> list[int]:
        """Ids of the project's deleted work items still in its recycle bin (a preview API)."""
        body = await self._json(
            "GET",
            "/wit/recyclebin",
            what="the recycle bin listing",
            params={"api-version": _RECYCLE_BIN_API_VERSION},
            idempotent=True,
        )
        return [int(w["id"]) for w in body.get("value", [])]

    async def get_work_items(self, ids: list[int]) -> list[dict[str, Any]]:
        """Batch-fetch work items by id (chunks of 200, $expand=all), collected into one list."""
        results: list[dict[str, Any]] = []
        async for batch in self.iter_work_items(ids):
            results.extend(batch)
        return results

    async def iter_work_items(self, ids: list[int]) -> AsyncIterator[list[dict[str, Any]]]:
        """Yield work items one 200-id batch at a time so callers can store as they go."""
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
            body = self.parse_json(resp, what="batch work-item fetch")
            value = body.get("value") if isinstance(body, dict) else None
            yield list(value) if isinstance(value, list) else []


__all__ = ["AzureClient"]
