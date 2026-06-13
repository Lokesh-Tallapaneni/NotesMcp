"""Tests for TodoistAdapter.sync()."""

from __future__ import annotations

import json as _json
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from notesmcp.adapters.todoist import TodoistAdapter
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import Item, ItemQuery

pytestmark = pytest.mark.asyncio

_NOW = "2026-05-19T12:00:00.000000Z"


def _project_api(td_id: str, name: str = "Proj", **kw: object) -> dict:
    return {
        "id": td_id,
        "name": name,
        "parent_id": None,
        "is_archived": False,
        "is_deleted": False,
        "added_at": _NOW,
        "updated_at": _NOW,
        **kw,
    }


def _label_api(td_id: str, name: str = "tag") -> dict:
    return {"id": td_id, "name": name, "is_deleted": False}


def _item_api(td_id: str, **kw: object) -> dict:
    return {
        "id": td_id,
        "content": "Task",
        "description": "",
        "checked": False,
        "completed_at": None,
        "due": None,
        "project_id": None,
        "priority": 1,
        "added_at": _NOW,
        "updated_at": _NOW,
        "section_id": None,
        "parent_id": None,
        "labels": [],
        "is_deleted": False,
        **kw,
    }


def _section_api(td_id: str, name: str = "Sprint") -> dict:
    return {"id": td_id, "name": name, "project_id": None, "is_deleted": False}


def _make_sync_handler(
    *,
    projects: list[dict] | None = None,
    labels: list[dict] | None = None,
    items: list[dict] | None = None,
    sections: list[dict] | None = None,
    sync_token: str = "next-token",
) -> respx.patterns.Pattern:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "sync_token": sync_token,
                "full_sync": False,
                "items": items or [],
                "projects": projects or [],
                "labels": labels or [],
                "sections": sections or [],
                "temp_id_mapping": {},
                "sync_status": {},
            },
        )

    return handler  # type: ignore[return-value]


async def test_first_sync_pulls_projects_labels_items(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(
        side_effect=_make_sync_handler(
            projects=[_project_api("p1", "MyProject")],
            labels=[_label_api("l1", "work")],
            items=[_item_api("i1", content="Task One", project_id="p1", labels=["work"])],
        )
    )
    await adapter.sync()
    projects = await adapter.list_projects()
    assert any(p.name == "MyProject" for p in projects)
    tags = await adapter.list_tags()
    assert any(t.name == "work" for t in tags)
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    assert items[0].title == "Task One"
    assert items[0].project_id is not None


async def test_second_sync_uses_stored_sync_token(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    call_count = 0
    captured_tokens: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        # The auth probe POSTs once during open(); sync calls are 2nd onward.
        body = request.content.decode()
        # Extract sync_token from form body
        for part in body.split("&"):
            if part.startswith("sync_token="):
                captured_tokens.append(part.split("=", 1)[1])
        return httpx.Response(
            200,
            json={
                "sync_token": "token-after-first",
                "full_sync": False,
                "items": [],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {},
                "sync_status": {},
            },
        )

    respx_mock.post("/api/v1/sync", name="sync").mock(side_effect=handler)
    await adapter.sync()  # first sync uses "*"
    # Second response returns a different token
    respx_mock.post("/api/v1/sync", name="sync2").mock(
        return_value=httpx.Response(
            200,
            json={
                "sync_token": "token-after-second",
                "full_sync": False,
                "items": [],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {},
                "sync_status": {},
            },
        )
    )

    # Re-use the same handler to capture the second call's token
    def handler2(request: httpx.Request) -> httpx.Response:
        body = request.content.decode()
        for part in body.split("&"):
            if part.startswith("sync_token="):
                captured_tokens.append(part.split("=", 1)[1])
        return httpx.Response(
            200,
            json={
                "sync_token": "token-after-second",
                "full_sync": False,
                "items": [],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {},
                "sync_status": {},
            },
        )

    respx_mock.post("/api/v1/sync", name="sync2").mock(side_effect=handler2)
    await adapter.sync()  # second sync should use "token-after-first"
    # captured_tokens[0] is the first sync call; [1] is the second
    assert len(captured_tokens) >= 2
    assert captured_tokens[1] == "token-after-first"


async def test_sync_preserves_local_only_fields(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    """Re-sync must preserve snoozed_until and archived set locally."""
    item = Item(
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
        created_at=datetime(2026, 5, 19, tzinfo=UTC),
        updated_at=datetime(2026, 5, 19, tzinfo=UTC),
        archived=False,
    )
    td_id = "td-preserve-1"
    cmd_uuid_holder: list[str] = []

    def create_handler(request: httpx.Request) -> httpx.Response:
        parsed = parse_qs(request.content.decode())
        cmds = _json.loads(parsed["commands"][0])
        cmd_uuid_holder.append(cmds[0]["uuid"])
        return httpx.Response(
            200,
            json={
                "sync_token": "after-create",
                "full_sync": False,
                "items": [_item_api(td_id, content="t")],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {item.id: td_id},
                "sync_status": {cmd_uuid_holder[0]: "ok"},
            },
        )

    respx_mock.post("/api/v1/sync", name="create").mock(side_effect=create_handler)
    await adapter.create_item(item)

    # Archive locally to set local-only state
    await adapter.archive_item(item.id)

    # Sync returns the same item — archived should stay 1
    respx_mock.post("/api/v1/sync", name="resync").mock(
        side_effect=_make_sync_handler(
            items=[_item_api(td_id, content="t")],
            sync_token="after-resync",
        )
    )
    await adapter.sync()
    refreshed = await adapter.get_item(item.id)
    assert refreshed.archived is True


async def test_sync_item_with_is_deleted_removes_from_cache(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    td_id = "td-del-1"
    item_id_holder: list[str] = []

    def create_handler(request: httpx.Request) -> httpx.Response:
        parsed = parse_qs(request.content.decode())
        cmds = _json.loads(parsed["commands"][0])
        cmd_uuid = cmds[0]["uuid"]
        item_id_holder.append(cmds[0]["temp_id"])
        return httpx.Response(
            200,
            json={
                "sync_token": "after-create",
                "full_sync": False,
                "items": [_item_api(td_id)],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {item_id_holder[0]: td_id},
                "sync_status": {cmd_uuid: "ok"},
            },
        )

    item = Item(
        id=new_item_id(),
        title="soon gone",
        body="",
        is_task=True,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=datetime(2026, 5, 19, tzinfo=UTC),
        updated_at=datetime(2026, 5, 19, tzinfo=UTC),
        archived=False,
    )
    respx_mock.post("/api/v1/sync", name="create").mock(side_effect=create_handler)
    await adapter.create_item(item)

    # Sync returns item with is_deleted=True
    respx_mock.post("/api/v1/sync", name="delete-sync").mock(
        side_effect=_make_sync_handler(
            items=[_item_api(td_id, is_deleted=True)],
            sync_token="after-delete",
        )
    )
    await adapter.sync()
    with pytest.raises(NotFoundError):
        await adapter.get_item(item.id)


async def test_sync_subtask_creates_dependency(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    parent_td = "td-par-1"
    child_td = "td-child-1"
    respx_mock.post("/api/v1/sync", name="sync").mock(
        side_effect=_make_sync_handler(
            items=[
                _item_api(parent_td, content="Parent"),
                _item_api(child_td, content="Child", parent_id=parent_td),
            ],
        )
    )
    await adapter.sync()
    # Both items should be cached
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 2
    parent_local_id = next(i.id for i in items if i.title == "Parent")
    child_local_id = next(i.id for i in items if i.title == "Child")
    blockers = await adapter.list_blockers(child_local_id)
    assert parent_local_id in blockers


async def test_sync_subtask_parent_cleared_removes_dep(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    parent_td = "td-par-2"
    child_td = "td-child-2"
    # First sync: child has parent
    respx_mock.post("/api/v1/sync", name="sync1").mock(
        side_effect=_make_sync_handler(
            items=[
                _item_api(parent_td, content="Parent2"),
                _item_api(child_td, content="Child2", parent_id=parent_td),
            ],
            sync_token="tok1",
        )
    )
    await adapter.sync()
    items = await adapter.find_items(ItemQuery())
    child_local_id = next(i.id for i in items if i.title == "Child2")
    blockers_before = await adapter.list_blockers(child_local_id)
    assert len(blockers_before) == 1

    # Second sync: child has no parent
    respx_mock.post("/api/v1/sync", name="sync2").mock(
        side_effect=_make_sync_handler(
            items=[
                _item_api(parent_td, content="Parent2"),
                _item_api(child_td, content="Child2", parent_id=None),
            ],
            sync_token="tok2",
        )
    )
    await adapter.sync()
    blockers_after = await adapter.list_blockers(child_local_id)
    assert len(blockers_after) == 0


async def test_sync_priority_creates_synthetic_tag(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/api/v1/sync", name="sync").mock(
        side_effect=_make_sync_handler(
            items=[_item_api("td-prio-1", priority=3)],
        )
    )
    await adapter.sync()
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    tags = await adapter.list_tags()
    tag_names = {t.name for t in tags}
    assert "p2" in tag_names
    item_tag_ids = items[0].tag_ids
    p2_tag = next(t for t in tags if t.name == "p2")
    assert p2_tag.id in item_tag_ids


async def test_sync_section_creates_synthetic_tag(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    section_td_id = "sec-1"
    respx_mock.post("/api/v1/sync", name="sync").mock(
        side_effect=_make_sync_handler(
            sections=[_section_api(section_td_id, "Sprint 1")],
            items=[_item_api("td-sec-item-1", section_id=section_td_id)],
        )
    )
    await adapter.sync()
    tags = await adapter.list_tags()
    tag_names = {t.name for t in tags}
    assert "section:Sprint 1" in tag_names
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 1
    section_tag = next(t for t in tags if t.name == "section:Sprint 1")
    assert section_tag.id in items[0].tag_ids
