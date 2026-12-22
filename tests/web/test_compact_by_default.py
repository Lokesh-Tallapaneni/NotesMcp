"""MCP item reads send body previews unless asked for compact=false (API-016)."""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.web.serialization import COMPACT_BODY_CHARS
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
LONG = "word " * COMPACT_BODY_CHARS


@pytest.fixture
def long_note(client: TestClient) -> str:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "Quarterly plan", "body": LONG}, headers=H)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/queries/find-items?is_task=false",
        "/api/v1/queries/find-items?ids={id}",
        "/api/v1/queries/search?q=quarterly",
    ],
)
def test_a_list_read_sends_a_preview_unless_asked_for_the_whole_body(
    client: TestClient,  # noqa: F811
    long_note: str,
    path: str,
) -> None:
    url = path.format(id=long_note)
    short = client.get(url, headers=H).json()["items"][0]
    assert short["body_truncated"] is True and len(short["body"]) == COMPACT_BODY_CHARS
    whole = client.get(url + "&compact=false", headers=H).json()["items"][0]
    assert whole["body_truncated"] is False and whole["body"] == LONG
