"""The change log and its review actions publish named response fields (docs/api-schema-gaps.md)."""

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


ENTRY = CHANGE | {
    "request_id",
    "item_exists",
    "diff",
    "review",
    "refused",
    "needed",
    "revertable",
    "preview",
}


def test_the_change_log_names_its_fields(spec: dict[str, Any]) -> None:
    schema = response_schema(spec, "/api/v1/changes", "get")
    assert set(fields(spec, schema)) == {"items", "next_cursor", "limit", "total", "names"}
    assert set(fields(spec, list_item(spec, fields(spec, schema)["items"]))) == ENTRY


def test_the_review_actions_name_their_answers(spec: dict[str, Any]) -> None:
    for path in (
        "/api/v1/changes/{change_id}/accept",
        "/api/v1/changes/{change_id}/revert",
    ):
        assert set(fields(spec, response_schema(spec, path, "post"))) == {
            "id",
            "item_id",
            "review_state",
        }
    accepted = response_schema(spec, "/api/v1/changes/accept-all", "post")
    assert set(fields(spec, accepted)) == {"accepted", "change_ids"}


def test_the_answers_are_unchanged(client: TestClient) -> None:
    queue = client.get("/api/v1/changes?review=pending", headers=H).json()
    assert queue["total"] == 1 and queue["items"][0]["item_title"] == "By the agent"
    assert set(queue["items"][0]) == ENTRY
    feed = client.get("/api/v1/changes", headers=H).json()
    assert feed["items"] and set(feed["items"][0]) >= CHANGE
    kept = client.post("/api/v1/changes/accept-all", json={}, headers=H).json()
    assert kept["accepted"] == len(kept["change_ids"]) == 1
