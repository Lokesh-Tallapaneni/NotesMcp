"""An unsynced (placeholder) item is reported as such, so the page can explain it."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _placeholder(client: TestClient) -> str:  # noqa: F811
    cache = client.app.state.service.cache
    made = asyncio.run(
        cache.ensure_placeholder(
            id="01PLACEHOLDER000000000000A",
            source="azure",
            external_id="900",
            title="Compliance 2026",
            external_url="https://dev.azure.com/acme/_workitems/edit/900",
        )
    )
    return str(made)


def test_a_placeholder_is_flagged_with_its_status_and_link(client: TestClient) -> None:  # noqa: F811
    item = _placeholder(client)
    data = client.get(f"/api/v1/items/{item}/view", headers=H).json()
    assert data["placeholder"] is True and data["status"] == "placeholder"
    assert data["source"] == "azure" and data["external_url"].endswith("/edit/900")


def test_a_normal_item_is_not_flagged(client: TestClient) -> None:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "Mine"}, headers=H).json()["id"]
    data = client.get(f"/api/v1/items/{made}/view", headers=H).json()
    assert data["placeholder"] is False and data["status"] == "open"
