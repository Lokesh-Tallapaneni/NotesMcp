"""Review fixes over HTTP: bad definitions and filter values are 422s, never 500s."""

from __future__ import annotations

from typing import Any

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401
from tests.web.test_records_routes import H, _find, _jobs, _project


@pytest.mark.parametrize(
    "changes",
    [{"minimum": "5"}, {"max_length": "x"}, {"required": "false"}],
    ids=lambda c: next(iter(c)),
)
def test_a_malformed_field_is_a_422(client: TestClient, changes: dict[str, Any]) -> None:  # noqa: F811
    project = _project(client)
    definition = {"name": "Q", "purpose": "", "fields": [{"name": "a", "kind": "text", **changes}]}
    body = {"project_id": project, "definition": definition}
    assert (
        client.post(
            "/api/v1/record-types/manage", json={"action": "define", **body}, headers=H
        ).status_code
        == 422
    )


def test_a_bad_mode_is_a_422_not_a_false_name_conflict(client: TestClient) -> None:  # noqa: F811
    project = _project(client)
    definition = {
        "name": "Q",
        "purpose": "",
        "mode": "strict",
        "fields": [{"name": "a", "kind": "text"}],
    }
    body = {"project_id": project, "definition": definition}
    assert (
        client.post(
            "/api/v1/record-types/manage", json={"action": "define", **body}, headers=H
        ).status_code
        == 422
    )


def test_a_filter_value_that_is_an_object_is_a_422(client: TestClient) -> None:  # noqa: F811
    project = _jobs(client)
    filters = [{"field": "status", "op": "eq", "value": {"a": 1}}]
    assert _find(client, project, "Job", filters=filters).status_code == 422
