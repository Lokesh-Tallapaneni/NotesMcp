"""Sync checkpoints move forward by time, not by text, and a resumed run always gets past them."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import respx
from httpx import Request, Response

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources._budget import Checkpoint
from notesmcp.sources.github.source import GitHubSource
from notesmcp.sources.notion.source import NotionSource
from tests.databases import make_cache
from tests.providers._context import source_context

_BASE = datetime(2026, 1, 1, tzinfo=UTC)
_SAME_MINUTE = 250  # more pages than one run's budget share the first minute
_TOTAL = 260
_CAP = 100


def _ts(minute: int) -> str:
    return (_BASE + timedelta(minutes=minute)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _minute(n: int) -> int:
    return 0 if n <= _SAME_MINUTE else n - _SAME_MINUTE


@pytest.fixture
async def cache(tmp_path: Any) -> Any:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.parametrize(
    ("stored", "newer"),
    [
        ("2026-01-01T10:00:00Z", "2026-01-01T10:00:00.1Z"),
        ("2026-01-01T10:00:00.25Z", "2026-01-01T10:00:00.3Z"),
        ("2026-01-01T10:00:00+00:00", "2026-01-01T10:00:00.5Z"),
        ("2026-01-01T12:00:00+02:00", "2026-01-01T10:00:01Z"),
    ],
)
async def test_advance_compares_instants_not_text(
    cache: UnifiedCache, stored: str, newer: str
) -> None:
    checkpoint = Checkpoint(cache.get_source_store("notion"), "k")
    await checkpoint.advance(stored)
    await checkpoint.advance(newer)
    assert await checkpoint.get() == newer


async def test_advance_never_moves_back(cache: UnifiedCache) -> None:
    checkpoint = Checkpoint(cache.get_source_store("notion"), "k")
    await checkpoint.advance("2026-01-01T10:00:00.5Z")
    await checkpoint.advance("2026-01-01T10:00:00Z")
    assert await checkpoint.get() == "2026-01-01T10:00:00.5Z"


def _page(n: int) -> dict[str, object]:
    return {
        "object": "page",
        "id": f"page-{n:04d}",
        "url": f"https://www.notion.so/page-{n:04d}",
        "created_time": _ts(0),
        "last_edited_time": _ts(_minute(n)),
        "archived": False,
        "properties": {"Name": {"type": "title", "title": [{"plain_text": f"Page {n}"}]}},
    }


def _notion_query(request: Request) -> Response:
    body = json.loads(request.content)
    since = ((body.get("filter") or {}).get("last_edited_time") or {}).get("on_or_after")
    rows = [n for n in range(1, _TOTAL + 1) if since is None or _ts(_minute(n)) >= since]
    start = int(body.get("start_cursor", "0"))
    more = start + 100 < len(rows)
    return Response(
        200,
        json={
            "results": [_page(n) for n in rows[start : start + 100]],
            "has_more": more,
            "next_cursor": str(start + 100) if more else None,
        },
    )


async def test_notion_resume_gets_past_pages_sharing_one_minute(cache: UnifiedCache) -> None:
    settings = Settings(notion_token="t", notion_database_id="db", sync_max_items_per_run=_CAP)
    src = NotionSource(source_context(cache, "notion", settings))
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.post("/v1/databases/db/query").mock(side_effect=_notion_query)
        for _ in range(3):
            await src.sync(since=None, identity=None)
    await src.close()
    assert await cache.count_items(source="notion") == _TOTAL


def _issue(n: int) -> dict[str, object]:
    return {
        "number": n,
        "html_url": f"https://github.com/o/r/issues/{n}",
        "title": f"Issue {n}",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": _ts(0),
        "updated_at": _ts(_minute(n)),
        "pull_request": None,
    }


def _github_issues(request: Request) -> Response:
    params = dict(request.url.params)
    since = params.get("since")
    rows = [n for n in range(1, _TOTAL + 1) if since is None or _ts(_minute(n)) >= since]
    page = int(params.get("page", "1"))
    headers = {}
    if page * 100 < len(rows):
        query = "&".join(f"{k}={v}" for k, v in {**params, "page": str(page + 1)}.items())
        headers["Link"] = f'<https://api.github.com/repos/o/r/issues?{query}>; rel="next"'
    window = rows[(page - 1) * 100 : page * 100]
    return Response(200, json=[_issue(n) for n in window], headers=headers)


async def test_github_resume_gets_past_issues_sharing_one_timestamp(cache: UnifiedCache) -> None:
    settings = Settings(github_token="t", github_owners="o/r", sync_max_items_per_run=_CAP)
    src = GitHubSource(source_context(cache, "github", settings))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/repos/o/r/issues").mock(side_effect=_github_issues)
        for _ in range(3):
            await src.sync(since=None, identity=None)
    await src.close()
    assert await cache.count_items(source="github") == _TOTAL
