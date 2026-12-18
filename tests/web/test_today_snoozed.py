"""Snoozed tasks stay off Today (web, badge and MCP) until they wake, and are never listed twice."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.core.paths import UI_PREFIX
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"


def _make(client: TestClient, title: str, due: datetime) -> str:  # noqa: F811
    r = client.post(f"{P}/items", json={"title": title, "is_task": True}, headers=H)
    item = str(r.json()["id"])
    client.patch(f"{P}/items/{item}", json={"due": due.isoformat()}, headers=H)
    return item


def _snooze(client: TestClient, item: str, until: datetime) -> None:  # noqa: F811
    client.patch(f"{P}/items/{item}", json={"snoozed_until": until.isoformat()}, headers=H)


def _act_now(client: TestClient) -> set[str]:  # noqa: F811
    return {r["id"] for r in client.get(f"{UI_PREFIX}/today/view", headers=H).json()["act_now"]}


def _mcp_today(client: TestClient) -> set[str]:  # noqa: F811
    body = client.get(f"{P}/queries/agent-context", headers=H).json()
    return {r["id"] for r in [*body["overdue"], *body["due_today"]]}


def test_a_snoozed_overdue_task_is_off_every_today_surface(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    item = _make(client, "snoozed late", now - timedelta(days=3))
    _snooze(client, item, now + timedelta(days=2))
    assert item not in _act_now(client)
    assert item not in _mcp_today(client)


def test_the_today_badge_does_not_count_a_snoozed_task(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    _make(client, "late", now - timedelta(days=3))
    snoozed = _make(client, "snoozed late", now - timedelta(days=3))
    _snooze(client, snoozed, now + timedelta(days=2))
    badge = client.get(f"{UI_PREFIX}/nav/counts", headers=H).json()["today"]
    assert badge == len(_act_now(client)) == 1


def test_an_unsnoozed_overdue_task_is_on_every_today_surface(client: TestClient) -> None:  # noqa: F811
    item = _make(client, "late", datetime.now(UTC) - timedelta(days=3))
    assert item in _act_now(client)
    assert item in _mcp_today(client)


def test_web_and_mcp_today_agree_on_the_same_workspace(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    _make(client, "late", now - timedelta(days=2))
    _snooze(client, _make(client, "snoozed", now - timedelta(days=2)), now + timedelta(days=1))
    assert _act_now(client) == _mcp_today(client)


def test_a_task_in_act_now_is_not_listed_again_as_a_snooze_return(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    item = _make(client, "late and woken", now - timedelta(days=2))
    _snooze(client, item, now + timedelta(minutes=1))
    client.patch(f"{P}/items/{item}", json={"snoozed_until": None}, headers=H)
    view = client.get(f"{UI_PREFIX}/today/view", headers=H).json()
    back = {r["id"] for r in view["back_from_snooze"]}
    assert item in {r["id"] for r in view["act_now"]}
    assert item not in back
