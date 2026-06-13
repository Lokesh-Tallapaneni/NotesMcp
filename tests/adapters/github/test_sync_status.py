"""Tests for GitHubAdapter.sync_status() diagnostic helper."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter

pytestmark = pytest.mark.asyncio


async def test_sync_status_reports_empty_cache(adapter: GitHubAdapter) -> None:
    status = await adapter.sync_status()
    assert status["backend"] == "github"
    assert status["owner"] == "o"
    assert status["repo"] == "r"
    assert status["items_cached"] == 0
    assert status["milestones_cached"] == 0
    assert status["labels_cached"] == 0
    assert status["last_sync_at"] is None


async def test_sync_status_reports_rate_limit(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    """After any API call returning rate-limit headers, status reflects them."""
    respx_mock.post("/repos/o/r/labels", name="lbl").mock(
        return_value=httpx.Response(
            201,
            json={"id": 1, "name": "bug"},
            headers={"X-RateLimit-Remaining": "4998"},
        )
    )
    await adapter.get_or_create_tag("bug")
    status = await adapter.sync_status()
    assert status["ratelimit_remaining"] == 4998


async def test_sync_status_counts_after_sync(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L").mock(
        return_value=httpx.Response(200, json=[{"id": 1, "name": "bug"}])
    )
    respx_mock.get(
        "/repos/o/r/milestones",
        params={"state": "all", "per_page": "100"},
        name="M",
    ).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": 100,
                    "number": 1,
                    "title": "v1",
                    "state": "open",
                    "created_at": "2026-05-18T12:00:00Z",
                    "updated_at": "2026-05-18T12:00:00Z",
                }
            ],
        )
    )
    respx_mock.get(
        "/repos/o/r/issues",
        params={"state": "all", "per_page": "100"},
        name="I",
    ).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "number": 1,
                    "title": "t",
                    "body": "",
                    "state": "open",
                    "closed_at": None,
                    "labels": [],
                    "milestone": None,
                    "created_at": "2026-05-18T12:00:00Z",
                    "updated_at": "2026-05-18T12:00:00Z",
                }
            ],
        )
    )
    await adapter.sync()
    status = await adapter.sync_status()
    assert status["items_cached"] == 1
    assert status["milestones_cached"] == 1
    assert status["labels_cached"] == 1
    assert status["last_sync_at"] is not None
