"""Tests for TodoistAdapter item write methods."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.todoist import TodoistAdapter
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, new_item_id
from notesmcp.core.models import Item

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 19, 12, 0, tzinfo=UTC)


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


def _sync_response(
    items=None,
    projects=None,
    labels=None,
    temp_id_mapping=None,
    status_uuid=None,
) -> dict:
    sync_status = {status_uuid: "ok"} if status_uuid else {}
    return {
        "sync_token": "t1",
        "full_sync": False,
        "items": items or [],
        "projects": projects or [],
        "labels": labels or [],
        "sections": [],
        "temp_id_mapping": temp_id_mapping or {},
        "sync_status": sync_status,
    }


def _item_api(td_id: str, **overrides: object) -> dict:
    base: dict = {
        "id": td_id,
        "content": "t",
        "description": "",
        "checked": False,
        "completed_at": None,
        "due": None,
        "project_id": None,
        "priority": 1,
        "added_at": "2026-05-19T12:00:00.000000Z",
        "updated_at": "2026-05-19T12:00:00.000000Z",
        "section_id": None,
        "parent_id": None,
        "labels": [],
    }
    base.update(overrides)
    return base


async def test_create_item_posts_command_and_caches(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(title="hello")
    td_id = "td-new-1"
    cmd_uuid_holder: list[str] = []

    def handle_sync(request: httpx.Request) -> httpx.Response:
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        cmd_uuid_holder.append(cmds[0]["uuid"])
        return httpx.Response(
            200,
            json=_sync_response(
                items=[_item_api(td_id, content="hello")],
                temp_id_mapping={item.id: td_id},
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["id"] == item.id
    assert row["td_id"] == td_id
    assert row["state"] == "open"


async def test_create_item_overlays_local_fields(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = _item(due_at=due, archived=False)
    td_id = "td-loc-1"

    def handle_sync(request: httpx.Request) -> httpx.Response:
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        return httpx.Response(
            200,
            json=_sync_response(
                items=[_item_api(td_id, due=None)],  # API doesn't echo due
                temp_id_mapping={item.id: td_id},
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["due_at"] == due.isoformat()


async def test_create_item_with_project_uses_service_project_id(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    """Regression: project_id in cache must use service-provided id, not td-project-{td_id}."""
    from notesmcp.core.ids import new_project_id

    project_id = new_project_id()
    project_td_id = "proj-td-99"
    await adapter._cache.upsert_project(
        {
            "id": project_id,
            "td_id": project_td_id,
            "name": "P",
            "parent_id": None,
            "archived": 0,
            "created_at": "2026-05-19T12:00:00Z",
            "updated_at": "2026-05-19T12:00:00Z",
        }
    )
    item = _item(project_id=project_id)
    td_id = "td-proj-item-1"

    def handle_sync(request: httpx.Request) -> httpx.Response:
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        # API echoes project_id as the Todoist td_id (not the service id)
        return httpx.Response(
            200,
            json=_sync_response(
                items=[_item_api(td_id, project_id=project_td_id)],
                temp_id_mapping={item.id: td_id},
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["project_id"] == item.project_id  # not f"td-project-{project_td_id}"


async def test_create_item_with_done_true_sends_complete_followup(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(done=True)
    td_id = "td-done-1"
    call_count = 0

    def handle_sync(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        call_count += 1
        if call_count == 1:
            return httpx.Response(
                200,
                json=_sync_response(
                    items=[_item_api(td_id, checked=False)],
                    temp_id_mapping={item.id: td_id},
                    status_uuid=cmds[0]["uuid"],
                ),
            )
        # Second call: item_complete
        return httpx.Response(
            200,
            json=_sync_response(
                items=[_item_api(td_id, checked=True, completed_at="2026-05-19T12:00:00Z")],
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    assert call_count == 2
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["state"] == "closed"


async def test_create_item_error_code_22_raises_not_found_error(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()

    def handle_sync(request: httpx.Request) -> httpx.Response:
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        return httpx.Response(
            200,
            json={
                "sync_token": "t1",
                "full_sync": False,
                "items": [],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {},
                "sync_status": {cmds[0]["uuid"]: {"error_code": 22, "error": "Project not found"}},
            },
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    with pytest.raises(NotFoundError):
        await adapter.create_item(item)


async def test_create_item_validation_error_raises_validation_error(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()

    def handle_sync(request: httpx.Request) -> httpx.Response:
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        return httpx.Response(
            200,
            json={
                "sync_token": "t1",
                "full_sync": False,
                "items": [],
                "projects": [],
                "labels": [],
                "sections": [],
                "temp_id_mapping": {},
                "sync_status": {cmds[0]["uuid"]: {"error_code": 28, "error": "Invalid input"}},
            },
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    with pytest.raises(ValidationError):
        await adapter.create_item(item)


async def test_update_item_patches_and_caches(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item(title="original")
    td_id = "td-upd-1"
    call_count = 0

    def handle_sync(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        call_count += 1
        content = "original" if call_count == 1 else "new title"
        return httpx.Response(
            200,
            json=_sync_response(
                items=[_item_api(td_id, content=content)],
                temp_id_mapping={item.id: td_id} if call_count == 1 else {},
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    updated = replace(item, title="new title", updated_at=_now())
    await adapter.update_item(updated)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["title"] == "new title"


async def test_update_item_toggles_state_when_done_changes(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    td_id = "td-toggle-1"
    call_count = 0

    def handle_sync(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        call_count += 1
        checked = call_count > 1
        return httpx.Response(
            200,
            json=_sync_response(
                items=[_item_api(td_id, checked=checked)],
                temp_id_mapping={item.id: td_id} if call_count == 1 else {},
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    closed = replace(item, done=True, done_at=_now())
    await adapter.update_item(closed)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["state"] == "closed"


async def test_update_item_missing_raises(adapter: TodoistAdapter) -> None:
    item = _item()
    with pytest.raises(NotFoundError):
        await adapter.update_item(item)


async def test_archive_item_is_cache_only(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    item = _item()
    td_id = "td-arch-1"
    sync_call_count = 0

    def handle_sync(request: httpx.Request) -> httpx.Response:
        nonlocal sync_call_count
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        sync_call_count += 1
        return httpx.Response(
            200,
            json=_sync_response(
                items=[_item_api(td_id)],
                temp_id_mapping={item.id: td_id},
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    count_after_create = sync_call_count
    await adapter.archive_item(item.id)
    # archive must not make any additional API calls
    assert sync_call_count == count_after_create
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["archived"] == 1


async def test_archive_missing_raises(adapter: TodoistAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_item(ItemId(new_item_id()))


async def test_create_item_caches_without_entity_echo(
    adapter: TodoistAdapter, respx_mock: respx.MockRouter
) -> None:
    """Regression: the live Todoist v1 API returns only temp_id_mapping +
    sync_status on writes — never the created entity. The cache row must be
    built from the domain object, not from an echoed `items` array."""
    item = _item(title="no echo", body="b")
    td_id = "td-noecho-1"

    def handle_sync(request: httpx.Request) -> httpx.Response:
        import json
        import urllib.parse

        body = urllib.parse.parse_qs(request.content.decode())
        cmds = json.loads(body["commands"][0])
        # Bare v1 write response: empty resource arrays.
        return httpx.Response(
            200,
            json=_sync_response(
                items=[],
                temp_id_mapping={item.id: td_id},
                status_uuid=cmds[0]["uuid"],
            ),
        )

    respx_mock.post("/api/v1/sync").mock(side_effect=handle_sync)
    await adapter.create_item(item)
    row = await adapter._cache.get_item_row(item.id)
    assert row is not None
    assert row["id"] == item.id
    assert row["td_id"] == td_id
    assert row["title"] == "no echo"
    assert row["body"] == "b"
