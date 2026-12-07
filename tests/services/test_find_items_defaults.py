"""find_items decides which arguments were passed against the route's real defaults."""

from __future__ import annotations

import inspect

from notesmcp.services import item_queries
from notesmcp.web.api.queries import find_items
from tests.web.conftest import client  # noqa: F401


def test_the_services_defaults_match_the_route_signature() -> None:
    signature = inspect.signature(find_items).parameters
    for name, default in item_queries._DEFAULTS.items():
        assert signature[name].default == default, name


def test_a_cursor_page_offers_the_cursor_not_an_offset(client) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    headers = {"X-Requested-With": "NotesMCP"}
    for n in range(5):
        client.post("/api/v1/items", json={"title": f"t{n}"}, headers=headers)
    first = client.get("/api/v1/queries/find-items", params={"limit": 2}).json()
    second = client.get(
        "/api/v1/queries/find-items", params={"limit": 2, "cursor": first["next_cursor"]}
    ).json()
    assert second["next_cursor"] and second["limit"] == 2
    assert "next_offset" not in second and "truncated" not in second
