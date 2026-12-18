"""A pinned item says so in every read that returns it, not only in find-items."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _overdue_pinned_task(client: TestClient) -> str:  # noqa: F811
    due = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    made = client.post(
        "/api/v1/items", json={"title": "Pay rent", "is_task": True, "due": due}, headers=H
    )
    assert made.status_code == 201, made.text
    item = made.json()["id"]
    assert (
        client.patch(f"/api/v1/items/{item}", json={"pinned": True}, headers=H).status_code == 200
    )
    return str(item)


def _rows(body: dict, bucket: str, item: str) -> list[dict]:
    return [row for row in body[bucket] if row["id"] == item]


def test_today_review_and_agent_context_report_the_pin(client: TestClient) -> None:  # noqa: F811
    item = _overdue_pinned_task(client)
    since = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    reads = {
        "today": (client.get("/api/v1/queries/agent-context").json(), "overdue"),
        "review": (client.get("/api/v1/queries/review", params={"since": since}).json(), "created"),
        "agent_context": (client.get("/api/v1/queries/agent-context").json(), "overdue"),
    }
    for name, (body, bucket) in reads.items():
        rows = _rows(body, bucket, item)
        assert rows, f"{name}: item missing from {bucket}"
        assert rows[0]["pinned"] is True, name
        assert rows[0]["pinned_at"], name
