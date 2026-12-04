"""The shortcut reads nobody called are gone; ``find_items`` with filters replaces them.

``GET /queries/inbox``, ``/queries/ready-to-work``, ``/queries/stale-tasks``,
``/queries/backend-info`` and ``POST /sources/assigned-to-me``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}

REMOVED = [
    ("get", "/api/v1/queries/inbox"),
    ("get", "/api/v1/queries/ready-to-work"),
    ("get", "/api/v1/queries/stale-tasks"),
    ("get", "/api/v1/queries/backend-info"),
    ("post", "/api/v1/sources/assigned-to-me"),
]


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(create_app(service=asyncio.run(_build_aggregator())))


@pytest.mark.parametrize(("method", "path"), REMOVED, ids=[f"{m} {p}" for m, p in REMOVED])
def test_the_shortcut_reads_are_gone(client: TestClient, method: str, path: str) -> None:
    client.post("/api/v1/items", json={"title": "a real item", "is_task": True}, headers=H)
    r = getattr(client, method)(path, headers=H, **({"json": {}} if method == "post" else {}))
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])
