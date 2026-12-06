"""A record type nested deeper than the limit is refused with a 422, never a crash."""

from __future__ import annotations

from typing import Any

from veloce import TestClient

from notesmcp.core import limits
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _nested(depth: int) -> dict[str, Any]:
    field: dict[str, Any] = {"name": "leaf", "kind": "text"}
    for level in range(depth - 1):
        field = {"name": f"level{level}", "kind": "object", "fields": [field]}
    return {"name": "Deep", "fields": [field]}


def _define(client: TestClient, definition: dict[str, Any]) -> Any:  # noqa: F811
    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Nest"}, headers=H
    ).json()["id"]
    body = {"action": "define", "project_id": project, "definition": definition}
    return client.post("/api/v1/record-types/manage", json=body, headers=H)


def test_a_type_at_the_nesting_limit_is_saved(client: TestClient) -> None:  # noqa: F811
    assert _define(client, _nested(limits.MAX_FIELD_DEPTH)).status_code == 200


def test_a_type_nested_one_level_deeper_is_refused(client: TestClient) -> None:  # noqa: F811
    r = _define(client, _nested(limits.MAX_FIELD_DEPTH + 1))
    assert r.status_code == 422 and "nested" in r.text


def test_a_type_nested_a_hundred_deep_is_refused(client: TestClient) -> None:  # noqa: F811
    assert _define(client, _nested(120)).status_code == 422


def test_a_raw_body_thousands_of_levels_deep_is_refused_not_a_crash(
    client: TestClient,  # noqa: F811
) -> None:
    import json

    project = client.post(
        "/api/v1/projects/manage", json={"action": "create", "name": "Raw"}, headers=H
    ).json()["id"]
    field = '{"name": "leaf", "kind": "text"}'
    for level in range(3_000):
        field = f'{{"name": "l{level}", "kind": "object", "fields": [{field}]}}'
    body = (
        f'{{"action": "define", "project_id": {json.dumps(project)}, '
        f'"definition": {{"name": "Deep", "fields": [{field}]}}}}'
    )
    r = client.post(
        "/api/v1/record-types/manage",
        content=body.encode(),
        headers={**H, "content-type": "application/json"},
    )
    assert 400 <= r.status_code < 500, (r.status_code, r.text[:200])
