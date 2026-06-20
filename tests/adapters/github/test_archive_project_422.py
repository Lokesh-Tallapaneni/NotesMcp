"""Regression: archive_project should translate a 422 to ValidationError.

Prior to the shared HTTP error helper, the inline ladder in
`archive_project` was missing the 422 branch — it fell through to a generic
`AdapterError`. After the refactor, `translate_http_error` covers it.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import new_project_id
from notesmcp.core.models import Project

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


def _milestone_payload(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": 9999,
        "number": 1,
        "title": "P",
        "state": "open",
        "created_at": "2026-05-18T12:00:00Z",
        "updated_at": "2026-05-18T12:00:00Z",
    }
    base.update(overrides)
    return base


async def test_archive_project_422_translates_to_validation_error(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    project = Project(
        id=new_project_id(),
        name="P",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    respx_mock.post("/repos/o/r/milestones", name="create").mock(
        return_value=httpx.Response(201, json=_milestone_payload(number=11))
    )
    await adapter.create_project(project)
    respx_mock.patch("/repos/o/r/milestones/11", name="close").mock(
        return_value=httpx.Response(422, json={"message": "Validation Failed"})
    )
    with pytest.raises(ValidationError) as excinfo:
        await adapter.archive_project(project.id)
    assert excinfo.value.field == "payload"
    assert "Validation Failed" in excinfo.value.reason
