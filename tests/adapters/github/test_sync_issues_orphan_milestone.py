"""Regression: issue referencing an un-synced milestone must null project_id.

If `_sync_milestones` races (cache lacks the milestone the API returns on an
issue), `_sync_issues` previously upserted an item row with a synthesized
`project_id` like `gh-milestone-7` that did not exist in `gh_projects`,
which aborted the sync with `sqlite3.IntegrityError` under FK enforcement.

The fix resolves project_id via the cache and nulls it when the milestone is
absent, so the issue is still synced and the FK invariant holds.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.models import ItemQuery

pytestmark = pytest.mark.asyncio


async def test_sync_nulls_project_id_when_milestone_absent_from_cache(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L").mock(
        return_value=httpx.Response(200, json=[])
    )
    # Milestones endpoint returns empty — simulates the race where the issue
    # references a milestone that has not yet been cached.
    respx_mock.get(
        "/repos/o/r/milestones",
        params={"state": "all", "per_page": "100"},
        name="M",
    ).mock(return_value=httpx.Response(200, json=[]))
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
                    "title": "issue with orphan milestone",
                    "body": "",
                    "state": "open",
                    "closed_at": None,
                    "labels": [],
                    "milestone": {"id": 999, "number": 42, "title": "ghost"},
                    "created_at": "2026-05-18T12:00:00Z",
                    "updated_at": "2026-05-18T12:00:00Z",
                }
            ],
        )
    )

    await adapter.sync()

    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    assert items[0].title == "issue with orphan milestone"
    assert items[0].project_id is None
