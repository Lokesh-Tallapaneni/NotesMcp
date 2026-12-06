"""Lists that used to stop at their cap can be read to the end with ``cursor`` / ``next_cursor``."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
def setup() -> tuple[TestClient, AggregatorService]:
    svc = asyncio.run(_build_aggregator())
    return TestClient(create_app(service=svc)), svc


def _walk(client: TestClient, url: str, ident: Callable[[Any], str]) -> list[str]:
    seen: list[str] = []
    cursor: str | None = None
    sep = "&" if "?" in url else "?"
    while True:
        after = f"&cursor={cursor}" if cursor else ""
        r = client.get(f"{url}{sep}limit=2{after}", headers=H)
        assert r.status_code == 200, r.text
        body = r.json()
        assert len(body["items"]) <= 2
        seen += [ident(row) for row in body["items"]]
        cursor = body["next_cursor"]
        if cursor is None:
            return seen


def test_project_updates_page_to_the_end(setup: tuple[TestClient, AggregatorService]) -> None:
    client, _ = setup
    pid = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Paged"}, headers=H
    ).json()["id"]
    for n in range(5):
        client.post(f"/api/v1/projects/{pid}/updates", json={"body": f"u{n}"}, headers=H)
    seen = _walk(client, f"/api/v1/projects/{pid}/updates", lambda u: u["body"])
    assert sorted(seen) == [f"u{n}" for n in range(5)]


def test_inbox_changes_page_to_the_end(setup: tuple[TestClient, AggregatorService]) -> None:
    client, svc = setup
    agent = asyncio.run(ak.mint(svc.cache, label="agent", kind="agent"))
    auth = {**H, "Authorization": f"Bearer {agent.token}"}
    for n in range(5):
        r = client.post("/api/v1/items", json={"title": f"t{n}"}, headers=auth)
        assert r.status_code == 201, r.text
    count = client.get("/api/v1/inbox/changes", headers=H).json()["total"]
    seen = _walk(client, "/api/v1/inbox/changes", lambda c: str(c["id"]))
    assert len(seen) == len(set(seen)) == count >= 5


def test_rejected_writes_page_to_the_end(setup: tuple[TestClient, AggregatorService]) -> None:
    client, _ = setup
    pid = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Fails"}, headers=H
    ).json()["id"]
    definition = {
        "name": "Loose",
        "purpose": "",
        "mode": "enforce",
        "fields": [
            {"name": "n", "kind": "number", "minimum": 0},
            {"name": "tag", "kind": "text"},
        ],
    }
    made = client.post(
        "/api/v1/record-types/manage",
        json={"action": "define", "project_id": pid, "definition": definition},
        headers=H,
    )
    assert made.status_code == 200, made.text
    mistakes = [{"n": -1}, {"n": "x"}, {"tag": 5}, {"extra": 1}, {"n": -1, "tag": 5}]
    for values in mistakes:
        body = {"project_id": pid, "type_name": "Loose", "values": values}
        assert client.post("/api/v1/records", json=body, headers=H).status_code == 422
    url = f"/api/v1/record-history/failures?project_id={pid}"
    total = client.get(url, headers=H).json()["total"]
    seen = _walk(client, url, lambda e: str(e["id"]))
    assert len(seen) == len(set(seen)) == total >= 3
