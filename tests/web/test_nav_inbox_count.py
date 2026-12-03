"""The sidebar's Inbox badge counts exactly what the Inbox page lists."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _page_entries(client: TestClient) -> int:  # noqa: F811
    """What the inbox page lists: agent changes + source problems + act-now + back-from-snooze."""
    today = client.get("/api/v1/today/view", headers=H).json()
    nav = client.get("/api/v1/nav/counts", headers=H).json()
    changes = client.get("/api/v1/inbox/changes", headers=H).json()["changes"]
    sources = [s for s in nav["sources"] if s["state"] in {"not_configured", "failing", "stale"}]
    return len(changes) + len(sources) + len(today["act_now"]) + len(today["back_from_snooze"])


def _badge(client: TestClient) -> int:  # noqa: F811
    return int(client.get("/api/v1/nav/counts", headers=H).json()["inbox"])


def _make(client: TestClient, title: str, due: str | None = None) -> str:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H)
    item = str(r.json()["id"])
    if due is not None:
        client.patch(f"/api/v1/items/{item}", json={"due": due}, headers=H)
    return item


def _agent(client: TestClient) -> dict[str, str]:  # noqa: F811
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="bot", scope="write")).token
    return {**H, "Authorization": f"Bearer {token}"}


def test_an_empty_workspace_has_an_empty_inbox(client: TestClient) -> None:  # noqa: F811
    assert _badge(client) == 0 == _page_entries(client)


def test_overdue_and_due_today_items_count(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    _make(client, "late", due=(now - timedelta(days=3)).isoformat())
    _make(client, "today", due=now.replace(hour=23, minute=0, second=0).isoformat())
    assert _badge(client) == _page_entries(client) == 2


def test_future_undated_and_finished_items_do_not_count(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    _make(client, "later", due=(now + timedelta(days=5)).isoformat())
    _make(client, "undated")
    done = _make(client, "finished", due=(now - timedelta(days=2)).isoformat())
    client.patch(f"/api/v1/items/{done}", json={"done": True}, headers=H)
    assert _badge(client) == _page_entries(client) == 0


def test_agent_changes_count_until_they_are_accepted(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "edited by an agent")
    client.patch(f"/api/v1/items/{item}", json={"title": "agent edit"}, headers=_agent(client))
    assert _badge(client) == _page_entries(client) == 1
    client.post("/api/v1/inbox/changes/accept-all", json={}, headers=H)
    assert _badge(client) == _page_entries(client) == 0


def test_everything_adds_up_together(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    _make(client, "late", due=(now - timedelta(days=1)).isoformat())
    woke = _make(client, "woke today")
    client.patch(f"/api/v1/items/{woke}", json={"snoozed_until": now.isoformat()}, headers=H)
    client.patch(f"/api/v1/items/{woke}", json={"title": "woke edited"}, headers=_agent(client))
    assert _badge(client) == _page_entries(client) >= 2
