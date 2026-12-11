"""Reproductions for production-deployment-plan P17: provider syncs must stream page by page,
stop at a per-run cap or deadline, and resume from a checkpoint instead of starting over."""

from __future__ import annotations

import dataclasses
import re
from datetime import UTC, datetime, timedelta

import pytest
import respx
from httpx import Request, Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.github.source import GitHubSource
from notesmcp.sources.notion.source import NotionSource
from tests.databases import make_cache
from tests.providers._context import source_context

BASE = datetime(2026, 1, 1, tzinfo=UTC)
TOTAL = 300
CAP = 150


def _ts(n: int) -> str:
    return (BASE + timedelta(minutes=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


# ----------------------------------------------------------------------------- GitHub


def _issue(n: int) -> dict[str, object]:
    return {
        "id": n,
        "number": n,
        "html_url": f"https://github.com/owner/repo/issues/{n}",
        "title": f"Issue {n}",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": _ts(0),
        "updated_at": _ts(n),
        "pull_request": None,
    }


def _github_source(cache: UnifiedCache, cap: int = CAP) -> GitHubSource:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    settings.sync_max_items_per_run = cap
    return GitHubSource(source_context(cache, "github", settings))


class _GitHubServer:
    """Serves /issues ascending by updated, honours `since`, paginates 100 at a time."""

    def __init__(self, cache: UnifiedCache) -> None:
        self.cache = cache
        self.requests: list[dict[str, str]] = []
        self.cached_at_request: list[int] = []

    async def __call__(self, request: Request) -> Response:
        params = dict(request.url.params)
        self.requests.append(params)
        page = int(params.get("page", "1"))
        since = params.get("since")
        rows = [n for n in range(1, TOTAL + 1) if since is None or _ts(n) >= since]
        window = rows[(page - 1) * 100 : page * 100]
        self.cached_at_request.append(await self.cache.count_items(source="github"))
        headers = {}
        if page * 100 < len(rows):
            next_params = {**params, "page": str(page + 1)}
            query = "&".join(f"{k}={v}" for k, v in next_params.items())
            headers["Link"] = (
                f'<https://api.github.com/repos/owner/repo/issues?{query}>; rel="next"'
            )
        return Response(200, json=[_issue(n) for n in window], headers=headers)


async def _sync_github(src: GitHubSource, server: _GitHubServer):
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(side_effect=server)
        return await src.sync(since=None, identity=None)


async def test_p17_github_streams_pages_into_the_cache(cache: UnifiedCache) -> None:
    server = _GitHubServer(cache)
    result = await _sync_github(_github_source(cache, cap=10_000), server)
    assert result.outcome == "ok" and await cache.count_items(source="github") == TOTAL
    # Page 1 was already upserted when the next page was requested: nothing is held until the end.
    assert server.cached_at_request[:2] == [0, 100]
    assert server.requests[0]["sort"] == "updated" and server.requests[0]["direction"] == "asc"


async def test_p17_github_stops_at_the_cap_and_resumes_from_a_checkpoint(
    cache: UnifiedCache,
) -> None:
    src = _github_source(cache)
    server = _GitHubServer(cache)
    first = await _sync_github(src, server)
    assert first.outcome == "partial"
    after_first = await cache.count_items(source="github")
    assert CAP <= after_first < TOTAL

    server.requests.clear()
    second = await _sync_github(src, server)
    assert second.outcome == "ok"
    assert await cache.count_items(source="github") == TOTAL
    assert "since" in server.requests[0], "resume must not start from the beginning"

    server.requests.clear()
    third = await _sync_github(src, server)  # nothing new: only the boundary item comes back
    assert third.outcome == "ok" and third.items_upserted <= 2
    assert await cache.count_items(source="github") == TOTAL


async def test_p17_github_stops_at_the_deadline(cache: UnifiedCache) -> None:
    src = _github_source(cache, cap=10_000)
    src._settings = dataclasses.replace(src._settings, sync_deadline_secs=0)
    result = await _sync_github(src, _GitHubServer(cache))
    assert result.outcome == "partial"
    assert 0 < await cache.count_items(source="github") < TOTAL


# ----------------------------------------------------------------------------- Notion


def _page(n: int) -> dict[str, object]:
    return {
        "object": "page",
        "id": f"page-{n:04d}",
        "url": f"https://www.notion.so/page-{n:04d}",
        "created_time": _ts(0),
        "last_edited_time": _ts(n),
        "archived": False,
        "properties": {"Name": {"type": "title", "title": [{"plain_text": f"Page {n}"}]}},
    }


class _NotionServer:
    def __init__(self, cache: UnifiedCache) -> None:
        self.cache = cache
        self.bodies: list[dict] = []
        self.cached_when_second_page_served: list[int] = []

    async def __call__(self, request: Request) -> Response:
        import json

        body = json.loads(request.content)
        self.bodies.append(body)
        since = ((body.get("filter") or {}).get("last_edited_time") or {}).get("on_or_after")
        rows = [n for n in range(1, TOTAL + 1) if since is None or _ts(n) >= since]
        start = int(body.get("start_cursor", "0"))
        window = rows[start : start + 100]
        if start == 100:
            self.cached_when_second_page_served.append(
                await self.cache.count_items(source="notion")
            )
        more = start + 100 < len(rows)
        return Response(
            200,
            json={
                "results": [_page(n) for n in window],
                "has_more": more,
                "next_cursor": str(start + 100) if more else None,
            },
        )


def _notion_source(cache: UnifiedCache, cap: int = CAP) -> NotionSource:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    settings.sync_max_items_per_run = cap
    return NotionSource(source_context(cache, "notion", settings))


async def _sync_notion(src: NotionSource, server: _NotionServer):
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.post("/v1/databases/db-123/query").mock(side_effect=server)
        return await src.sync(since=None, identity=None)


async def test_p17_notion_streams_and_resumes(cache: UnifiedCache) -> None:
    src = _notion_source(cache)
    server = _NotionServer(cache)
    first = await _sync_notion(src, server)
    assert first.outcome == "partial"
    assert server.cached_when_second_page_served == [100]
    assert server.bodies[0]["sorts"] == [
        {"timestamp": "last_edited_time", "direction": "ascending"}
    ]

    server.bodies.clear()
    second = await _sync_notion(src, server)
    assert second.outcome == "ok" and await cache.count_items(source="notion") == TOTAL
    assert "filter" in server.bodies[0], "resume must filter on the checkpoint"


# ----------------------------------------------------------------------------- Azure


def _work_item(n: int, minute: int | None = None) -> dict[str, object]:
    return {
        "id": n,
        "fields": {
            "System.Title": f"Item {n}",
            "System.State": "Active",
            "System.CreatedDate": _ts(0),
            "System.ChangedDate": _ts(n if minute is None else minute),
        },
        "relations": [],
    }


class _AzureServer:
    def __init__(self, cache: UnifiedCache) -> None:
        self.cache = cache
        self.wiql_top: list[str | None] = []
        self.wiql_queries: list[str] = []
        self.cached_at_batch_fetch: list[int] = []
        self.changed: dict[int, int] = {n: n for n in range(1, TOTAL + 1)}
        self.edit_after_first_query: dict[int, int] = {}

    async def wiql(self, request: Request) -> Response:
        import json

        self.wiql_top.append(request.url.params.get("$top"))
        query = json.loads(request.content)["query"]
        self.wiql_queries.append(query)
        match = re.search(r"ChangedDate\] >= '([^']+)'", query)
        since = match.group(1).replace("+00:00", "Z") if match else None
        ordered = sorted(self.changed, key=lambda n: (self.changed[n], n))
        ids = [n for n in ordered if since is None or _ts(self.changed[n]) >= since]
        top = request.url.params.get("$top")
        if top:
            ids = ids[: int(top)]
        as_of = _ts(max(self.changed.values()))
        if len(self.wiql_queries) == 1:
            self.changed.update(self.edit_after_first_query)
        return Response(200, json={"asOf": as_of, "workItems": [{"id": n} for n in ids]})

    async def items(self, request: Request) -> Response:
        self.cached_at_batch_fetch.append(await self.cache.count_items(source="azure"))
        ids = [int(i) for i in request.url.params["ids"].split(",")]
        return Response(200, json={"value": [_work_item(n, self.changed[n]) for n in ids]})


def _azure_source(cache: UnifiedCache, cap: int = CAP) -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    settings.sync_max_items_per_run = cap
    return AzureSource(source_context(cache, "azure", settings))


async def _sync_azure(src: AzureSource, server: _AzureServer):
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        mock.get("/orgX/projectY/_apis/wit/fields").mock(
            return_value=Response(200, json={"value": []})
        )
        mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
            return_value=Response(200, json={"value": []})
        )
        mock.post("/orgX/projectY/_apis/wit/wiql").mock(side_effect=server.wiql)
        mock.get("/orgX/projectY/_apis/wit/workitems").mock(side_effect=server.items)
        return await src.sync(since=None, identity=None)


async def test_p17_azure_bounds_the_query_streams_batches_and_resumes(
    cache: UnifiedCache,
) -> None:
    src = _azure_source(cache, cap=250)  # two batches per run: 200 + 50
    server = _AzureServer(cache)
    first = await _sync_azure(src, server)
    assert first.outcome == "partial"
    assert server.wiql_top == ["250"], "WIQL must be limited with $top"
    # The second 200-id batch was fetched only after the first batch was in the cache.
    assert server.cached_at_batch_fetch[0] == 0 and server.cached_at_batch_fetch[1] > 0

    for _ in range(5):
        result = await _sync_azure(src, server)
        if result.outcome == "ok":
            break
    assert await cache.count_items(source="azure") == TOTAL
    assert "ChangedDate] >=" in server.wiql_queries[1], "later runs resume from the checkpoint"
    assert result.outcome == "ok"


async def test_p17_clearing_checkpoints_forces_a_full_resync(cache: UnifiedCache) -> None:
    src = _azure_source(cache, cap=10_000)
    server = _AzureServer(cache)
    await _sync_azure(src, server)
    await cache.clear_sync_checkpoints("azure")
    server.wiql_queries.clear()
    await _sync_azure(src, server)
    assert "ChangedDate] >=" not in server.wiql_queries[0]


async def test_an_item_edited_during_a_capped_run_does_not_hide_the_rest(
    cache: UnifiedCache,
) -> None:
    src = _azure_source(cache)
    server = _AzureServer(cache)
    server.edit_after_first_query = {1: TOTAL + 60}
    for _ in range(6):
        result = await _sync_azure(src, server)
        if result.outcome == "ok":
            break
    assert await cache.count_items(source="azure") == TOTAL
