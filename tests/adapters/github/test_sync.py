"""Tests for GitHubAdapter.sync()."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.models import ItemQuery

pytestmark = pytest.mark.asyncio


def _stub_empty(respx_mock: respx.MockRouter) -> None:
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="labels").mock(
        return_value=httpx.Response(200, json=[])
    )
    respx_mock.get(
        "/repos/o/r/milestones",
        params={"state": "all", "per_page": "100"},
        name="milestones",
    ).mock(return_value=httpx.Response(200, json=[]))
    respx_mock.get(
        "/repos/o/r/issues",
        params={"state": "all", "per_page": "100"},
        name="issues",
    ).mock(return_value=httpx.Response(200, json=[]))


async def test_first_sync_pulls_labels_milestones_and_issues(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L").mock(
        return_value=httpx.Response(
            200, json=[{"id": 1, "name": "bug"}, {"id": 2, "name": "urgent"}]
        )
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
                    "number": 7,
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
                    "title": "first issue",
                    "body": "body",
                    "state": "open",
                    "closed_at": None,
                    "labels": [{"id": 1, "name": "bug"}],
                    "milestone": {"id": 100, "number": 7, "title": "v1"},
                    "created_at": "2026-05-18T12:00:00Z",
                    "updated_at": "2026-05-18T12:00:00Z",
                }
            ],
        )
    )
    await adapter.sync()
    assert len(await adapter.list_tags()) == 2
    assert len(await adapter.list_projects()) == 1
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    assert items[0].title == "first issue"
    assert items[0].project_id is not None
    assert len(items[0].tag_ids) == 1


async def test_second_sync_uses_since_param(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    # Use side_effect lists so each consecutive call gets the next response
    # without duplicate-route ambiguity.
    respx_mock.get("/repos/o/r/labels", name="labels").mock(
        side_effect=[
            httpx.Response(200, json=[]),
            httpx.Response(200, json=[]),
        ]
    )
    respx_mock.get("/repos/o/r/milestones", name="milestones").mock(
        side_effect=[
            httpx.Response(200, json=[]),
            httpx.Response(200, json=[]),
        ]
    )
    issues_route = respx_mock.get("/repos/o/r/issues", name="issues").mock(
        side_effect=[
            httpx.Response(200, json=[]),
            httpx.Response(200, json=[]),
        ]
    )
    await adapter.sync()  # first sync — no `since`
    await adapter.sync()  # second sync — must include `since`
    # The second call is calls[1].
    second_request = issues_route.calls[1].request
    url = str(second_request.url)
    since_present = "since=" in url or second_request.url.params.get("since") is not None
    assert since_present


async def test_sync_skips_pull_requests(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L").mock(
        return_value=httpx.Response(200, json=[])
    )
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
                    "title": "actual issue",
                    "body": "",
                    "state": "open",
                    "closed_at": None,
                    "labels": [],
                    "milestone": None,
                    "created_at": "2026-05-18T12:00:00Z",
                    "updated_at": "2026-05-18T12:00:00Z",
                },
                {
                    "number": 2,
                    "title": "a PR",
                    "body": "",
                    "state": "open",
                    "closed_at": None,
                    "labels": [],
                    "milestone": None,
                    "pull_request": {"url": "https://example/pr"},
                    "created_at": "2026-05-18T12:00:00Z",
                    "updated_at": "2026-05-18T12:00:00Z",
                },
            ],
        )
    )
    await adapter.sync()
    items = await adapter.find_items(ItemQuery())
    titles = [it.title for it in items]
    assert "actual issue" in titles
    assert "a PR" not in titles


async def test_sync_preserves_local_only_fields(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    """Re-sync from the API must not wipe due_at set locally."""
    from datetime import UTC, datetime

    from notesmcp.core.ids import new_item_id
    from notesmcp.core.models import Item

    item = Item(
        id=new_item_id(),
        title="t",
        body="",
        is_task=True,
        done=False,
        done_at=None,
        due_at=datetime(2026, 7, 1, tzinfo=UTC),
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=datetime(2026, 5, 18, tzinfo=UTC),
        updated_at=datetime(2026, 5, 18, tzinfo=UTC),
        archived=False,
    )
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(
            201,
            json={
                "number": 50,
                "title": "t",
                "body": "",
                "state": "open",
                "closed_at": None,
                "labels": [],
                "milestone": None,
                "created_at": "2026-05-18T12:00:00Z",
                "updated_at": "2026-05-18T12:00:00Z",
            },
        )
    )
    await adapter.create_item(item)
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L").mock(
        return_value=httpx.Response(200, json=[])
    )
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
                    "number": 50,
                    "title": "t",
                    "body": "",
                    "state": "open",
                    "closed_at": None,
                    "labels": [],
                    "milestone": None,
                    "created_at": "2026-05-18T12:00:00Z",
                    "updated_at": "2026-05-18T13:00:00Z",
                }
            ],
        )
    )
    await adapter.sync()
    refreshed = await adapter.get_item(item.id)
    assert refreshed.due_at == datetime(2026, 7, 1, tzinfo=UTC)


async def test_idempotent_second_sync(adapter: GitHubAdapter, respx_mock: respx.MockRouter) -> None:
    _stub_empty(respx_mock)
    await adapter.sync()
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L2").mock(
        return_value=httpx.Response(200, json=[])
    )
    respx_mock.get(
        "/repos/o/r/milestones",
        params={"state": "all", "per_page": "100"},
        name="M2",
    ).mock(return_value=httpx.Response(200, json=[]))
    respx_mock.get("/repos/o/r/issues", name="I2").mock(return_value=httpx.Response(200, json=[]))
    await adapter.sync()  # must not raise
