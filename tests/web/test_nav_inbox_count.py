"""Every Inbox means one thing: open tasks with no project and no date (E-B2).

The badge (``nav/counts.inbox``), the web Inbox list (find-items) and the Inbox tab of
``tasks/view`` that the phone reads must count and list the same tasks.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
WEB_INBOX = (
    "/api/v1/queries/find-items?is_task=true&done=false&no_project=true&has_due=false"
    "&order_by=created&order=desc&compact=true&with_total=true"
)


def _make(client: TestClient, title: str, **fields: object) -> str:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": title, "is_task": True}, headers=H)
    item = str(r.json()["id"])
    if fields:
        client.patch(f"/api/v1/items/{item}", json=fields, headers=H)
    return item


def _badge(client: TestClient) -> int:  # noqa: F811
    return int(client.get("/api/ui/nav/counts", headers=H).json()["inbox"])


def _phone_inbox(client: TestClient, **params: str) -> dict[str, object]:  # noqa: F811
    query = "&".join(f"{k}={v}" for k, v in {"tab": "inbox", **params}.items())
    return dict(client.get(f"/api/ui/tasks/view?{query}", headers=H).json())


def _ids(rows: object) -> list[str]:
    assert isinstance(rows, list)
    return [str(r["id"]) for r in rows]


def test_the_inbox_count_is_named_as_the_page_is(client: TestClient) -> None:  # noqa: F811
    counts = client.get("/api/ui/nav/counts", headers=H).json()
    assert "inbox" in counts and "unsorted" not in counts


def test_the_badge_the_web_list_and_the_phone_list_agree(client: TestClient) -> None:  # noqa: F811
    now = datetime.now(UTC)
    project = client.post("/api/v1/projects", json={"name": "Ops"}, headers=H).json()["id"]
    first = _make(client, "first capture")
    second = _make(client, "second capture")
    _make(client, "has a date", due=(now + timedelta(days=2)).isoformat())
    _make(client, "has a project", project_id=project)
    _make(client, "asleep", snoozed_until=(now + timedelta(days=1)).isoformat())
    _make(client, "finished", done=True)
    _make(client, "put away", archived=True)
    web = client.get(WEB_INBOX, headers=H).json()
    phone = _phone_inbox(client)
    assert _ids(phone["items"]) == _ids(web["items"]) == [second, first]
    assert phone["total"] == web["total"] == _badge(client) == 2


def test_the_phone_inbox_pages_newest_first_without_gaps(client: TestClient) -> None:  # noqa: F811
    made = [_make(client, f"capture {n}") for n in range(5)]
    first = _phone_inbox(client, limit="2")
    rest = _phone_inbox(client, limit="10", cursor=str(first["next_cursor"]))
    assert _ids(first["items"]) + _ids(rest["items"]) == list(reversed(made))
    assert rest["next_cursor"] is None


def test_the_web_inbox_page_asks_for_exactly_this_list() -> None:
    # The page builds its own query; pinning it here keeps it on the one Inbox definition.
    js = (Path(__file__).parents[2] / "src/notesmcp/web/static/inbox.js").read_text(
        encoding="utf-8"
    )
    assert f'NM.findItemsPager("{WEB_INBOX.split("?", 1)[1]}", 100)' in js
