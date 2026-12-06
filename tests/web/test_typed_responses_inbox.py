"""The inbox and activity routes publish named response fields (docs/api-schema-gaps.md)."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.security.scope import Actor, acting_as
from notesmcp.web.app import create_app
from tests.web._openapi import fields, list_item, response_schema
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")

CHANGE = {
    "id",
    "item_id",
    "item_title",
    "source",
    "is_task",
    "op",
    "actor",
    "actor_kind",
    "is_agent",
    "at",
}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    svc = asyncio.run(_build_aggregator())
    c = TestClient(create_app(service=svc))

    async def agent_adds() -> None:
        with acting_as(AGENT):
            await svc.add_item(title="By the agent", is_task=True)

    asyncio.run(agent_adds())
    yield c


@pytest.fixture(scope="module")
def spec(client: TestClient) -> dict[str, Any]:
    out: dict[str, Any] = client.get("/openapi.json").json()
    return out


def test_the_review_queue_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/v1/inbox/changes", "get")
    assert set(fields(spec, schema)) == {"items", "next_cursor", "limit", "total", "names"}
    change = fields(spec, list_item(spec, fields(spec, schema)["items"]))
    assert set(change) == CHANGE | {"diff", "preview"}


def test_the_activity_feed_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/v1/activity/feed", "get")
    assert set(fields(spec, schema)) == {"items", "next_cursor", "limit", "total", "names"}
    event = fields(spec, list_item(spec, fields(spec, schema)["items"]))
    assert set(event) == CHANGE | {
        "item_exists",
        "diff",
        "review",
        "refused",
        "needed",
        "revertable",
    }


def test_the_review_actions_name_their_answers(spec: dict[str, Any]) -> None:
    for path in (
        "/api/v1/inbox/changes/{change_id}/accept",
        "/api/v1/inbox/changes/{change_id}/revert",
    ):
        assert set(fields(spec, response_schema(spec, path, "post"))) == {
            "id",
            "item_id",
            "review_state",
        }
    accepted = response_schema(spec, "/api/v1/inbox/changes/accept-all", "post")
    assert set(fields(spec, accepted)) == {"accepted"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    queue = client.get("/api/v1/inbox/changes", headers=H).json()
    assert queue["total"] == 1 and queue["items"][0]["item_title"] == "By the agent"
    assert set(queue["items"][0]) == CHANGE | {"diff", "preview"}
    feed = client.get("/api/v1/activity/feed", headers=H).json()
    assert feed["items"] and set(feed["items"][0]) >= CHANGE
    assert client.post("/api/v1/inbox/changes/accept-all", json={}, headers=H).json() == {
        "accepted": 1
    }
