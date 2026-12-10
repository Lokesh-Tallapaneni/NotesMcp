"""Assignee, status and labels are fields of ``update_item``; their own routes and tools are gone.

``POST /items/{id}/assignee|status|label`` and the MCP tools ``set_assignee``,
``set_remote_status`` and ``manage_label`` are removed. ``POST /items/{id}/comments`` stays.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import AdapterError, HeldByRuleError
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services.item_updates import update_item_fields
from notesmcp.web.app import create_app
from tests.aggregator.test_remote_writes_extended import (
    _make_svc,
    _seed_local,
    _seed_remote,
    _Source,
)

H = {"X-Requested-With": "NotesMCP"}
GONE = ["assignee", "status", "label"]


class _World:
    def __init__(self, supports: set[str] | None = None) -> None:
        self.gh = _Source("github", supports=supports)
        self.cache = UnifiedCache(path=":memory:")
        self.svc: AggregatorService

    async def open(self) -> None:
        await self.cache.open()
        await self.cache.migrate()
        self.svc = _make_svc(
            self.cache, {"local": _Source("local", is_remote=False), "github": self.gh}
        )
        await _seed_remote(self.cache)
        await _seed_local(self.cache)


def _client(supports: set[str] | None = None) -> tuple[TestClient, _World]:
    world = _World(supports)
    asyncio.run(world.open())
    return TestClient(create_app(service=world.svc)), world


@pytest.fixture
def world_client() -> Iterator[tuple[TestClient, _World]]:
    yield _client()


def _patch(client: TestClient, item: str, **body: Any):
    return client.patch(f"/api/v1/items/{item}", json=body, headers=H)


@pytest.mark.parametrize("verb", GONE)
def test_the_remote_write_routes_are_gone(
    world_client: tuple[TestClient, _World], verb: str
) -> None:
    client, _ = world_client
    r = client.post(f"/api/v1/items/R1/{verb}", json={}, headers=H)  # a real id: 200 if it survived
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_the_comment_route_stays(world_client: tuple[TestClient, _World]) -> None:
    client, world = world_client
    r = client.post("/api/v1/items/R1/comments", json={"body": "hi"}, headers=H)
    assert r.status_code == 201 and world.gh.calls == [
        ("add_comment", {"external_id": "42", "body": "hi"})
    ]
    assert r.json() == {
        "author": "me",
        "body": "hi",
        "created_at": "2026-01-01T00:00:00Z",
        "id": None,
        "author_kind": "source",
        "edited": False,
        "editable": False,
    }


def test_assignee_status_and_labels_reach_the_provider_in_one_edit(
    world_client: tuple[TestClient, _World],
) -> None:
    client, world = world_client
    r = _patch(
        client,
        "R1",
        assignee="octocat",
        status="completed",
        add_labels=["bug"],
        remove_labels=["wip"],
    )
    assert r.status_code == 200, r.text
    assert [c[0] for c in world.gh.calls] == [
        "set_assignee",
        "set_remote_status",
        "add_remote_label",
        "remove_remote_label",
    ]
    assert world.gh.calls[0][1]["assignee"] == "octocat"
    assert "warnings" not in r.json() or not r.json()["warnings"]


def test_an_empty_assignee_clears_it(world_client: tuple[TestClient, _World]) -> None:
    client, world = world_client
    assert _patch(client, "R1", assignee=None).status_code == 200
    assert world.gh.calls == [("set_assignee", {"external_id": "42", "assignee": None})]


def test_a_local_assignee_is_free_text_and_clears_with_empty(
    world_client: tuple[TestClient, _World],
) -> None:
    client, world = world_client
    assert _patch(client, "L1", assignee=" Sam ").status_code == 200
    assert asyncio.run(world.cache.get_assignees(["L1"])) == {"L1": "Sam"}
    assert _patch(client, "L1", assignee=None).status_code == 200
    assert asyncio.run(world.cache.get_assignees(["L1"])) == {}


def test_status_and_labels_on_a_local_item_are_refused_and_nothing_is_saved(
    world_client: tuple[TestClient, _World],
) -> None:
    client, world = world_client
    r = _patch(client, "L1", title="renamed", add_labels=["bug"])
    assert r.status_code == 409 and r.json()["code"] == "read_only"
    row = asyncio.run(world.cache.get_item_row("L1"))
    assert row is not None and row["title"] == "local item"


def test_a_stale_expected_updated_at_is_refused_before_the_provider_is_called(
    world_client: tuple[TestClient, _World],
) -> None:
    client, world = world_client
    r = _patch(client, "R1", assignee="octocat", expected_updated_at="2000-01-01T00:00:00+00:00")
    assert r.status_code == 409 and world.gh.calls == []


def test_only_the_first_write_carries_the_conflict_check(
    world_client: tuple[TestClient, _World],
) -> None:
    client, world = world_client
    row = asyncio.run(world.cache.get_item_row("R1"))
    assert row is not None
    r = _patch(
        client,
        "R1",
        assignee="octocat",
        add_labels=["bug"],
        expected_updated_at=str(row["updated_at"]),
    )
    assert r.status_code == 200, r.text
    assert len(world.gh.calls) == 2


def test_a_label_in_both_lists_is_refused_before_any_write(
    world_client: tuple[TestClient, _World],
) -> None:
    client, world = world_client
    r = _patch(client, "R1", assignee="octocat", add_labels=["bug"], remove_labels=["Bug"])
    assert r.status_code == 422 and "labels" in r.text and world.gh.calls == []


def test_a_blank_status_is_refused_before_any_write(
    world_client: tuple[TestClient, _World],
) -> None:
    client, world = world_client
    r = _patch(client, "R1", assignee="octocat", status="  ")
    assert r.status_code == 422 and r.json()["details"]["field"] == "status"
    assert world.gh.calls == []


def test_a_provider_failure_after_saved_fields_is_a_warning_naming_the_field() -> None:
    client, world = _client(supports={"set_assignee", "add_remote_label"})
    r = _patch(client, "R1", assignee="octocat", status="completed", add_labels=["bug"])
    assert r.status_code == 200, r.text
    warnings = r.json()["warnings"]
    assert len(warnings) == 1 and warnings[0].startswith("status was not changed")
    assert [c[0] for c in world.gh.calls] == ["set_assignee", "add_remote_label"]


def test_a_provider_failure_with_nothing_saved_still_raises() -> None:
    client, _world = _client(supports=set())
    r = _patch(client, "R1", status="completed")
    assert r.status_code == 409 and r.json()["code"] == "read_only"


def test_a_failure_after_a_local_field_saved_keeps_it_and_warns() -> None:
    client, _world = _client(supports=set())
    r = _patch(client, "R1", pinned=True, assignee="octocat")
    assert r.status_code == 200, r.text
    assert r.json()["warnings"][0].startswith("assignee was not changed")
    assert r.json()["pinned"] is True


def test_a_failure_in_a_middle_step_names_it_and_keeps_the_saved_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _client_unused, world = _client()

    async def _due_fails(*_args: object, **_kwargs: object) -> None:
        raise AdapterError(backend="local", message="disk full")

    monkeypatch.setattr(world.svc, "set_due", _due_fails)
    notes: list[str] = []

    async def edit() -> Any:
        return await update_item_fields(
            world.svc,
            "L1",
            title="renamed",
            body=None,
            is_task=None,
            due="2030-01-01",
            project_id=None,
            parent_id=None,
            add_tags=["later"],
            remove_tags=None,
            expected_updated_at=None,
            warnings=notes,
        )

    item = asyncio.run(edit())
    assert item.title == "renamed"
    assert len(notes) == 1 and notes[0].startswith("due was not changed"), notes
    tags = asyncio.run(world.cache.get_tag_names_for_items(["L1"]))
    assert tags.get("L1") == ["later"]


def test_a_held_edit_is_refused_before_any_local_field_is_saved() -> None:
    _client_unused, world = _client()
    agent = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")

    async def attempt() -> None:
        with acting_as(agent):
            await update_item_fields(
                world.svc,
                "R1",
                title=None,
                body=None,
                is_task=None,
                due=None,
                project_id=None,
                parent_id=None,
                add_tags=["x"],
                remove_tags=None,
                expected_updated_at=None,
                assignee="octocat",
            )

    with pytest.raises(HeldByRuleError):
        asyncio.run(attempt())
    assert world.gh.calls == []
    assert asyncio.run(world.cache.get_item_row("R1")) is not None
