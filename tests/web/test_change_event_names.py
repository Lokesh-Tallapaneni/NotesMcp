"""The three event lists name the same facts the same way."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
def client() -> TestClient:
    svc: AggregatorService = asyncio.run(_build_aggregator())
    token = asyncio.run(ak.mint(svc.cache, label="claude-laptop", kind="agent")).token
    c = TestClient(create_app(service=svc))
    headers = {**H, "Authorization": f"Bearer {token}"}
    item = c.post("/api/v1/items", json={"title": "Plan", "is_task": True}, headers=headers)
    c.patch(f"/api/v1/items/{item.json()['id']}", json={"title": "Plan B"}, headers=headers)
    return c


def test_change_log_lists_share_one_set_of_names(client: TestClient) -> None:
    review = client.get("/api/v1/changes?review=pending", headers=H).json()["items"]
    feed = client.get("/api/v1/changes", headers=H).json()["items"]
    shared = {"id", "item_id", "item_title", "source", "is_task", "op", "actor", "actor_kind", "at"}
    for entries in (review, feed):
        assert entries
        for e in entries:
            assert shared <= set(e)
            assert e["is_agent"] is True
            assert "actor_label" not in e


def test_the_change_log_uses_the_event_names(client: TestClient) -> None:
    events = client.get("/api/v1/changes", headers=H).json()["items"]
    assert events
    for e in events:
        assert {"id", "item_id", "item_title", "op", "at", "actor", "review"} <= set(e)
        assert "title" not in e and "occurred_at" not in e and "change_id" not in e


def test_item_history_has_no_second_actor_name(client: TestClient) -> None:
    item_id = client.get("/api/v1/queries/find-items", headers=H).json()["items"][0]["id"]
    changes = client.get(f"/api/v1/changes?item_id={item_id}", headers=H).json()["items"]
    assert changes and all("actor_label" not in c and c["actor"] for c in changes)


def test_today_recent_uses_item_title(client: TestClient) -> None:
    recent = client.get("/api/ui/today/view", headers=H).json()["recent"]
    assert recent and all("item_title" in e and "title" not in e for e in recent)
