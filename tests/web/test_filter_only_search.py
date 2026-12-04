"""A search made only of filters (#tag, tag:x, is:blocked, is:doing) finds the items it names."""

from __future__ import annotations

from urllib.parse import urlencode

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, tags: list[str] | None = None) -> str:  # noqa: F811
    body = {"title": title, "is_task": True, "tags": tags or []}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _found(client: TestClient, text: str) -> set[str]:  # noqa: F811
    query = urlencode({"text": text, "limit": 50})
    response = client.get(f"/api/v1/queries/find-items?{query}", headers=H)
    assert response.status_code == 200
    return {item["title"] for item in response.json()["items"]}


@pytest.fixture
def workspace(client: TestClient) -> TestClient:  # noqa: F811
    _make(client, "tagged one", ["backend"])
    _make(client, "tagged two", ["backend", "design"])
    _make(client, "untagged")
    _make(client, "on it", ["doing"])
    blocker = _make(client, "blocker")
    blocked = _make(client, "waiting task")
    added = client.post(
        "/api/v1/dependencies/manage",
        json={"action": "add", "blocker_id": blocker, "blocked_id": blocked},
        headers=H,
    )
    assert added.status_code == 200
    return client


@pytest.mark.parametrize("text", ["#backend", "tag:backend", "tag:#backend", "#BACKEND"])
def test_a_tag_alone_finds_the_items_that_carry_it(workspace: TestClient, text: str) -> None:
    assert _found(workspace, text) == {"tagged one", "tagged two"}


def test_two_tags_find_only_items_with_both(workspace: TestClient) -> None:
    assert _found(workspace, "#backend #design") == {"tagged two"}


def test_a_tag_nobody_carries_finds_nothing(workspace: TestClient) -> None:
    assert _found(workspace, "#nobody-has-this") == set()


def test_a_tag_plus_words_narrows_the_result(workspace: TestClient) -> None:
    assert _found(workspace, "#backend two") == {"tagged two"}


def test_is_blocked_alone_finds_the_task_waiting_on_an_open_blocker(workspace: TestClient) -> None:
    assert _found(workspace, "is:blocked") == {"waiting task"}


def test_is_doing_alone_finds_items_tagged_doing(workspace: TestClient) -> None:
    assert _found(workspace, "is:doing") == {"on it"}
