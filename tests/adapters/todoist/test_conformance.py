"""TodoistAdapter conformance against the shared StorageAdapter contract."""

from __future__ import annotations

import itertools
import json
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import unquote_plus

import httpx
import pytest_asyncio
import respx

from notesmcp.adapters.todoist import TodoistAdapter
from tests.adapters._conformance import ConformanceTests

_CREATED_AT = "2026-05-19T12:00:00.000000Z"


def _make_sync_handler():
    """Stateful command-aware /sync handler for the conformance suite."""
    item_counter = itertools.count(1)
    project_counter = itertools.count(1)
    label_counter = itertools.count(1)
    items_by_td_id: dict[str, dict] = {}
    projects_by_td_id: dict[str, dict] = {}
    labels_by_td_id: dict[str, dict] = {}
    labels_by_name: dict[str, dict] = {}
    sync_counter = itertools.count(1)

    def parse_form(content: bytes) -> dict[str, str]:
        form: dict[str, str] = {}
        for chunk in content.decode().split("&"):
            if not chunk:
                continue
            k, _, v = chunk.partition("=")
            form[unquote_plus(k)] = unquote_plus(v)
        return form

    def handler(request: httpx.Request) -> httpx.Response:
        form = parse_form(request.content)
        commands = json.loads(form.get("commands", "[]"))
        items_out: list[dict] = []
        projects_out: list[dict] = []
        labels_out: list[dict] = []
        temp_id_mapping: dict[str, str] = {}
        sync_status: dict[str, object] = {}

        for cmd in commands:
            t = cmd["type"]
            uuid = cmd["uuid"]
            args = cmd.get("args", {})

            if t == "item_add":
                td_id = f"td-item-{next(item_counter)}"
                temp_id_mapping[cmd["temp_id"]] = td_id
                entity = {
                    "id": td_id,
                    "content": args.get("content", ""),
                    "description": args.get("description", ""),
                    "checked": False,
                    "completed_at": None,
                    "due": args.get("due"),
                    "project_id": args.get("project_id"),
                    "priority": args.get("priority", 1),
                    "added_at": _CREATED_AT,
                    "updated_at": _CREATED_AT,
                    "section_id": None,
                    "parent_id": None,
                    "labels": args.get("labels", []),
                }
                items_by_td_id[td_id] = entity
                items_out.append(entity)
                sync_status[uuid] = "ok"

            elif t == "item_update":
                td_id = args["id"]
                entity = items_by_td_id.get(td_id)
                if entity is None:
                    sync_status[uuid] = {"error_code": 22, "error": "Item not found"}
                    continue
                if "content" in args:
                    entity["content"] = args["content"]
                if "description" in args:
                    entity["description"] = args["description"]
                if "labels" in args:
                    entity["labels"] = args["labels"]
                if "due" in args:
                    entity["due"] = args["due"]
                if "project_id" in args:
                    entity["project_id"] = args["project_id"]
                items_out.append(entity)
                sync_status[uuid] = "ok"

            elif t == "item_complete":
                td_id = args["id"]
                entity = items_by_td_id.get(td_id)
                if entity is None:
                    sync_status[uuid] = {"error_code": 22, "error": "Item not found"}
                    continue
                entity["checked"] = True
                entity["completed_at"] = _CREATED_AT
                items_out.append(entity)
                sync_status[uuid] = "ok"

            elif t == "item_uncomplete":
                td_id = args["id"]
                entity = items_by_td_id.get(td_id)
                if entity is None:
                    sync_status[uuid] = {"error_code": 22, "error": "Item not found"}
                    continue
                entity["checked"] = False
                entity["completed_at"] = None
                items_out.append(entity)
                sync_status[uuid] = "ok"

            elif t == "project_add":
                td_id = f"td-proj-{next(project_counter)}"
                temp_id_mapping[cmd["temp_id"]] = td_id
                entity = {
                    "id": td_id,
                    "name": args.get("name", ""),
                    "parent_id": args.get("parent_id"),
                    "is_archived": bool(args.get("is_archived")),
                    "added_at": _CREATED_AT,
                    "updated_at": _CREATED_AT,
                }
                projects_by_td_id[td_id] = entity
                projects_out.append(entity)
                sync_status[uuid] = "ok"

            elif t == "project_update":
                td_id = args["id"]
                entity = projects_by_td_id.get(td_id)
                if entity is None:
                    sync_status[uuid] = {"error_code": 22, "error": "Project not found"}
                    continue
                if "name" in args:
                    entity["name"] = args["name"]
                projects_out.append(entity)
                sync_status[uuid] = "ok"

            elif t == "project_archive":
                td_id = args["id"]
                entity = projects_by_td_id.get(td_id)
                if entity is None:
                    sync_status[uuid] = {"error_code": 22, "error": "Project not found"}
                    continue
                entity["is_archived"] = True
                projects_out.append(entity)
                sync_status[uuid] = "ok"

            elif t == "label_add":
                name = args.get("name", "")
                if name in labels_by_name:
                    sync_status[uuid] = {"error_code": 28, "error": "Label exists"}
                    continue
                td_id = f"td-label-{next(label_counter)}"
                temp_id_mapping[cmd["temp_id"]] = td_id
                entity = {"id": td_id, "name": name}
                labels_by_td_id[td_id] = entity
                labels_by_name[name] = entity
                labels_out.append(entity)
                sync_status[uuid] = "ok"

            else:
                sync_status[uuid] = {"error_code": 99, "error": f"unknown cmd {t}"}

        return httpx.Response(
            200,
            json={
                "sync_token": f"sync-{next(sync_counter)}",
                "full_sync": False,
                "items": items_out,
                "projects": projects_out,
                "labels": labels_out,
                "sections": [],
                "temp_id_mapping": temp_id_mapping,
                "sync_status": sync_status,
            },
            headers={"X-RateLimit-Remaining": "449"},
        )

    return handler


class TestTodoistConformance(ConformanceTests):
    @pytest_asyncio.fixture
    async def adapter(self, tmp_path: Path) -> AsyncIterator[TodoistAdapter]:
        with respx.mock(
            base_url="https://api.todoist.com", assert_all_called=False
        ) as mock:
            mock.post("/sync/v9/sync", name="sync").mock(
                side_effect=_make_sync_handler()
            )
            ad = TodoistAdapter(
                token="td_test",
                cache_path=tmp_path / "td.db",
            )
            await ad.open()
            try:
                yield ad
            finally:
                await ad.close()
