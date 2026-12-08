"""Refusals say what went wrong and what to do next; the error codes stay the same."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _note(client: TestClient) -> str:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "n", "is_task": False}, headers=H)
    return str(made.json()["id"])


def test_completing_a_note_explains_that_only_tasks_can_be_done(client: TestClient) -> None:  # noqa: F811
    response = client.patch(f"/api/v1/items/{_note(client)}", json={"done": True}, headers=H)
    assert response.status_code == 422
    assert response.json()["code"] == "validation"
    assert "turn it into a task" in response.json()["message"].lower()


def test_an_unreadable_date_gives_examples(client: TestClient) -> None:  # noqa: F811
    item = str(
        client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()["id"]
    )
    response = client.patch(f"/api/v1/items/{item}", json={"due": "blorp"}, headers=H)
    assert response.status_code == 422
    assert "tomorrow 9am" in response.json()["message"]


def test_an_unknown_search_filter_lists_the_ones_that_exist(client: TestClient) -> None:  # noqa: F811
    response = client.get("/api/v1/queries/find-items?q=is%3Anope", headers=H)
    assert response.status_code == 422
    message = response.json()["message"]
    assert "is not a search filter" in message and "overdue" in message
    assert "[" not in message, "the list is words, not a Python list"


def test_a_good_request_is_unaffected_by_the_wording_changes(client: TestClient) -> None:  # noqa: F811
    item = str(
        client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=H).json()["id"]
    )
    assert client.patch(f"/api/v1/items/{item}", json={"done": True}, headers=H).status_code == 200


BAD_FILTERS = [
    "is:nope",
    "is:waitng",
    "due:someday",
    "done:maybe",
    "is:open is:done",
    "source:nope",
]


@pytest.mark.parametrize("q", BAD_FILTERS)
def test_a_bad_search_filter_reads_as_a_sentence_without_the_field_name(
    client: TestClient,  # noqa: F811
    q: str,
) -> None:
    # The search box shows this message under the query, so "query: ..." would be jargon there.
    response = client.get("/api/v1/queries/find-items", params={"q": q}, headers=H)
    assert response.status_code == 422
    message = response.json()["message"]
    assert not message.startswith("query:"), message
    assert message[0].isupper() and message.endswith("."), message
