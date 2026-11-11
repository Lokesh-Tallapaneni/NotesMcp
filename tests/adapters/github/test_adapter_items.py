"""Tests for GitHubAdapter item write methods."""

from __future__ import annotations

import json as _json
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.errors import AdapterError, ConflictError, NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, new_item_id
from notesmcp.core.models import Item

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


def _item(**overrides: object) -> Item:
    base: dict = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=True,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    base.update(overrides)
    return Item(**base)


def _issue_payload(**overrides: object) -> dict:
    base = {
        "number": 7,
        "title": "t",
        "body": "",
        "state": "open",
        "closed_at": None,
        "milestone": None,
        "labels": [],
        "created_at": "2026-05-18T12:00:00Z",
        "updated_at": "2026-05-18T12:00:00Z",
    }
    base.update(overrides)
    return base


async def test_create_item_posts_to_github_and_caches(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(title="hello", body="world")
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(
            201,
            json=_issue_payload(number=7, title="hello", body="world"),
        )
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["id"] == item.id
    assert row["gh_number"] == 7
    assert row["title"] == "hello"
    assert row["state"] == "open"


async def test_create_item_overlays_local_fields(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = _item(due_at=due, archived=False)
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=8))
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["due_at"] == due.isoformat()


async def test_create_item_with_done_true_closes_after_create(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(done=True, done_at=_now())
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=9))
    )
    respx_mock.patch("/repos/o/r/issues/9", name="close").mock(
        return_value=httpx.Response(
            200,
            json=_issue_payload(number=9, state="closed", closed_at="2026-05-18T12:00:01Z"),
        )
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["state"] == "closed"
    assert row["closed_at"] == "2026-05-18T12:00:01Z"


async def test_create_item_failed_close_still_caches_the_remote_issue(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    """The issue exists remotely, so a failed close must not lose the cache row (no duplicates)."""
    item = _item(done=True, done_at=_now())
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=9))
    )
    respx_mock.patch("/repos/o/r/issues/9", name="close").mock(
        return_value=httpx.Response(500, json={"message": "boom"})
    )
    with pytest.raises(AdapterError):
        await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None and row["state"] == "open"
    with pytest.raises(ConflictError):
        await adapter.create_item(item)


async def test_create_item_422_raises_validation_error(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(422, json={"message": "Validation Failed"})
    )
    with pytest.raises(ValidationError):
        await adapter.create_item(item)


async def test_update_item_patches_and_caches(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(title="original")
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=10))
    )
    await adapter.create_item(item)
    updated = replace(item, title="new title", updated_at=_now())
    respx_mock.patch("/repos/o/r/issues/10", name="patch").mock(
        return_value=httpx.Response(200, json=_issue_payload(number=10, title="new title"))
    )
    await adapter.update_item(updated)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["title"] == "new title"


async def test_update_item_toggles_state_when_done_changes(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=11))
    )
    await adapter.create_item(item)
    closed = replace(item, done=True, done_at=_now())
    respx_mock.patch("/repos/o/r/issues/11", name="close").mock(
        return_value=httpx.Response(
            200, json=_issue_payload(number=11, state="closed", closed_at="2026-05-18T13:00:00Z")
        )
    )
    await adapter.update_item(closed)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["state"] == "closed"
    # Verify the request actually carried state="closed"
    req = respx_mock["close"].calls.last.request
    sent = _json.loads(req.content)
    assert sent["state"] == "closed"
    assert sent.get("state_reason") == "completed"


async def test_update_item_local_only_change_still_patches_title_body(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    """Even when only due_at changes, we PATCH (title+body+labels go through).

    This is intentional: PATCH is idempotent and cheap. Local-only fields are
    overlaid into the cache row after the response is received.
    """
    item = _item()
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=12))
    )
    await adapter.create_item(item)
    due = datetime(2026, 7, 1, tzinfo=UTC)
    updated = replace(item, due_at=due, updated_at=_now())
    respx_mock.patch("/repos/o/r/issues/12", name="patch").mock(
        return_value=httpx.Response(200, json=_issue_payload(number=12))
    )
    await adapter.update_item(updated)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["due_at"] == due.isoformat()


async def test_update_item_missing_raises(adapter: GitHubAdapter) -> None:
    item = _item()
    with pytest.raises(NotFoundError):
        await adapter.update_item(item)


async def test_archive_item_is_cache_only(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=20))
    )
    await adapter.create_item(item)
    await adapter.archive_item(item.id)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["archived"] == 1


async def test_archive_missing_raises(adapter: GitHubAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_item(ItemId(new_item_id()))


async def test_create_item_with_project_uses_service_project_id(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    """Regression: when an item has project_id and the API echoes the milestone,
    the cache row must store the service-provided project_id (not the deterministic
    gh-milestone-{number} id). Otherwise the FK to gh_projects.id fails."""
    from notesmcp.core.ids import new_project_id
    from notesmcp.core.models import Project

    project = Project(
        id=new_project_id(),
        name="P",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    respx_mock.post("/repos/o/r/milestones", name="mscreate").mock(
        return_value=httpx.Response(
            201,
            json={
                "id": 9001,
                "number": 3,
                "title": "P",
                "state": "open",
                "created_at": "2026-05-18T12:00:00Z",
                "updated_at": "2026-05-18T12:00:00Z",
            },
        )
    )
    await adapter.create_project(project)

    item = _item(project_id=project.id)
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(
            201,
            json=_issue_payload(
                number=44,
                milestone={"id": 9001, "number": 3, "title": "P"},
            ),
        )
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["project_id"] == project.id  # not "gh-milestone-3"


async def test_create_item_cache_row_matches_helper_output(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    """The cache row written by `create_item` must equal what `item_to_cache_params`
    produces directly. Guards against drift between the helper and the adapter."""
    from notesmcp.adapters.github._constants import IssueState
    from notesmcp.adapters.github._row import item_to_cache_params

    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = _item(title="canonical", body="b", due_at=due)
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(
            201,
            json=_issue_payload(number=77, title="canonical", body="b"),
        )
    )
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None

    expected = item_to_cache_params(
        item,
        gh_number=77,
        state=IssueState.OPEN,
        closed_at=None,
        etag=None,
        created_at="2026-05-18T12:00:00Z",
        updated_at="2026-05-18T12:00:00Z",
    )
    # Cache materializes a tag_ids_csv column derived from the link table;
    # compare only the columns the helper owns.
    for key, value in expected.items():
        assert row[key] == value, f"mismatch on {key}: {row[key]!r} vs {value!r}"


async def test_upsert_operational_error_is_not_conflict(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A transient sqlite OperationalError must not be misclassified as ConflictError."""
    item = _item()
    respx_mock.post("/repos/o/r/issues", name="create").mock(
        return_value=httpx.Response(201, json=_issue_payload(number=12))
    )

    async def _raise_locked(*_args: object, **_kwargs: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(adapter._cache, "upsert_item", _raise_locked)
    with pytest.raises(sqlite3.OperationalError):
        await adapter.create_item(item)
