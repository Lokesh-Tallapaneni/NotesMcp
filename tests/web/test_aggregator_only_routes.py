"""Endpoints that once needed the multi-source aggregator are served by the app."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"

CALLS: list[tuple[str, str, dict[str, object] | None]] = [
    ("GET", f"/api/v1/queries/find-items?ids={ID}", None),
    ("GET", "/api/v1/queries/find-items?source=github&external_id=a%2Fb%231", None),
    ("GET", "/api/v1/queries/summarize?group_by=source", None),
    ("GET", "/api/v1/queries/stats", None),
    ("POST", "/api/v1/tags/manage", {"action": "delete", "name": "x"}),
]


@pytest.mark.parametrize(("method", "path", "body"), CALLS, ids=lambda v: str(v)[:40])
def test_the_aggregator_serves_the_same_endpoints(
    client: TestClient,  # noqa: F811
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    r = (
        client.request(method, path, json=body, headers=H)
        if body is not None
        else client.request(method, path, headers=H)
    )
    assert r.status_code != 400 or r.json().get("code") != "not_aggregator"
