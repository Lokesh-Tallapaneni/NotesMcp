"""bulk_apply picks items by id, answers one result per item and gives the value it replaced."""

from __future__ import annotations

from typing import Any

import pytest
from veloce import TestClient

from notesmcp.core.limits import MAX_BULK_IDS
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, **fields: Any) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, **fields}
    response = client.post("/api/v1/items", json=body, headers=H)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _bulk(client: TestClient, **body: Any) -> dict[str, Any]:  # noqa: F811
    response = client.post("/api/v1/items/bulk", json=body, headers=H)
    assert response.status_code == 200, response.text
    return dict(response.json())


def _item(client: TestClient, item_id: str) -> dict[str, Any]:  # noqa: F811
    return dict(client.get(f"/api/v1/items/{item_id}", headers=H).json()["item"])


def test_ids_pick_only_those_items(client: TestClient) -> None:  # noqa: F811
    a, b = _make(client, "a"), _make(client, "b")
    out = _bulk(client, action="complete", ids=[a])
    assert [(r["id"], r["ok"], r["previous"]) for r in out["results"]] == [
        (a, True, {"done": False})
    ]
    assert _item(client, a)["done"] is True and _item(client, b)["done"] is False


def test_an_unknown_id_is_not_found_and_the_rest_still_apply(client: TestClient) -> None:  # noqa: F811
    a = _make(client, "a")
    out = _bulk(client, action="archive", ids=[a, "01NOSUCHITEM000000000000"])
    assert (out["matched"], out["applied"], out["skipped"]) == (2, 1, 1)
    missing = out["results"][1]
    assert missing["ok"] is False and missing["error"]["code"] == "not_found"
    assert missing["error"]["message"]


def test_a_note_cannot_be_completed_and_says_why(client: TestClient) -> None:  # noqa: F811
    note = _make(client, "note", is_task=False)
    (result,) = _bulk(client, action="complete", ids=[note])["results"]
    assert result["ok"] is False and result["error"]["code"] == "not_a_task"


@pytest.mark.parametrize(
    ("forward", "back", "field"),
    [
        ({"action": "archive"}, {"action": "restore"}, "archived"),
        ({"action": "complete"}, {"action": "reopen"}, "done"),
        ({"action": "snooze", "until": "tomorrow 9am"}, {"action": "wake"}, "snoozed_until"),
    ],
)
def test_each_action_has_a_bulk_reverse(
    client: TestClient,  # noqa: F811
    forward: dict[str, Any],
    back: dict[str, Any],
    field: str,
) -> None:
    ids = [_make(client, "a"), _make(client, "b")]
    before = [_item(client, i)[field] for i in ids]
    done = _bulk(client, ids=ids, **forward)
    assert [r["previous"] for r in done["results"]] == [{field: v} for v in before]
    undone = _bulk(client, ids=ids, **back)
    assert undone["applied"] == 2
    assert [_item(client, i)[field] for i in ids] == before


def test_move_and_due_give_the_old_value_to_put_back(client: TestClient) -> None:  # noqa: F811
    project = client.post("/api/v1/projects", json={"name": "P"}, headers=H).json()["id"]
    filed = _make(client, "filed", project_id=project, due="2027-01-05")
    loose = _make(client, "loose")
    moved = _bulk(client, action="move", ids=[filed, loose], project_id=None)
    assert [r["previous"] for r in moved["results"]] == [
        {"project_id": project},
        {"project_id": None},
    ]
    due = _bulk(client, action="set_due", ids=[filed], due=None)
    (previous,) = [r["previous"]["due"] for r in due["results"]]
    assert previous is not None and previous.startswith("2027-01-05")
    assert _item(client, filed)["due_at"] is None


def test_tag_gives_the_tag_names_the_item_had(client: TestClient) -> None:  # noqa: F811
    a = _make(client, "a", tags=["home", "errand"])
    out = _bulk(client, action="tag", ids=[a], add_tags=["work"], remove_tags=["home"])
    assert out["results"][0]["previous"] == {"tags": ["errand", "home"]}


@pytest.mark.parametrize(
    "body",
    [
        {"action": "archive"},
        {"action": "archive", "ids": ["x"], "query": {}},
        {"action": "archive", "ids": []},
        {"action": "archive", "ids": [f"id{n}" for n in range(MAX_BULK_IDS + 1)]},
    ],
)
def test_ids_or_query_exactly_one_and_not_too_many(
    client: TestClient,  # noqa: F811
    body: dict[str, Any],
) -> None:
    response = client.post("/api/v1/items/bulk", json=body, headers=H)
    assert response.status_code == 422 and response.json()["code"] == "validation"
