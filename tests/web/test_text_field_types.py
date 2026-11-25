"""A JSON number or list where a write expects text is a structured 422, not a 500.

The framework passes such a value straight to a parameter typed ``str``; the core validators
check the type (``core.models.require_text``, ``core.dates.parse_when``).
"""

from __future__ import annotations

import pytest
from veloce import TestClient

H = {"X-Requested-With": "NotesMCP"}


@pytest.mark.parametrize(
    ("path", "body", "field"),
    [
        ("/api/v1/items", {"title": 123}, "title"),
        ("/api/v1/items", {"title": ["a"]}, "title"),
        ("/api/v1/items", {"title": "a", "body": 5}, "body"),
        ("/api/v1/items", {"body": {"x": 1}}, "body"),
        ("/api/v1/items", {"title": "a", "due": 5}, "due"),
        ("/api/v1/items", {"title": "a", "tags": [1]}, None),
        ("/api/v1/tags/create", {"name": 5}, "tags"),
        ("/api/v1/projects/create", {"name": 7}, "name"),
    ],
)
def test_a_wrong_type_is_a_422(
    client: TestClient, path: str, body: dict[str, object], field: str | None
) -> None:
    response = client.post(path, json=body, headers=H)
    assert response.status_code == 422, response.text
    if field is not None:
        assert response.json()["details"]["field"] == field


@pytest.mark.parametrize("body", [{"title": 9}, {"body": [1]}, {"due": 3}, {"add_tags": [4]}])
def test_editing_with_a_wrong_type_never_crashes(
    client: TestClient, body: dict[str, object]
) -> None:
    """The edit route validates through a request model, which reads a number as its text."""
    item = client.post("/api/v1/items", json={"title": "edit me"}, headers=H).json()["id"]
    response = client.patch(f"/api/v1/items/{item}", json=body, headers=H)
    assert response.status_code in (200, 422), response.text
