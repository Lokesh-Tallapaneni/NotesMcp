"""Tests for GitHubAdapter project + tag write methods."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.errors import NotFoundError
from notesmcp.core.ids import ProjectId, new_project_id
from notesmcp.core.models import Project

pytestmark = pytest.mark.asyncio


def _now() -> datetime:
    return datetime(2026, 5, 18, 12, 0, tzinfo=UTC)


def _project(**overrides: object) -> Project:
    base: dict = dict(
        id=new_project_id(), name="P", parent_id=None,
        archived=False, created_at=_now(), updated_at=_now(),
    )
    base.update(overrides)
    return Project(**base)


def _milestone_payload(**overrides: object) -> dict:
    base = {
        "id": 9999, "number": 1, "title": "P", "state": "open",
        "created_at": "2026-05-18T12:00:00Z",
        "updated_at": "2026-05-18T12:00:00Z",
    }
    base.update(overrides)
    return base


async def test_create_project_posts_milestone_and_caches(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    project = _project(name="Wave 2")
    respx_mock.post("/repos/o/r/milestones", name="create").mock(
        return_value=httpx.Response(
            201, json=_milestone_payload(number=5, title="Wave 2")
        )
    )
    await adapter.create_project(project)
    gh_id = await adapter._cache.get_project_gh_id(project.id)
    assert gh_id == 5


async def test_create_project_with_unknown_parent_raises(
    adapter: GitHubAdapter,
) -> None:
    # parent_id accepted but must exist in the local cache
    project = _project(parent_id=ProjectId(new_project_id()))
    with pytest.raises(NotFoundError):
        await adapter.create_project(project)


async def test_update_project_patches_milestone(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    project = _project()
    respx_mock.post("/repos/o/r/milestones", name="create").mock(
        return_value=httpx.Response(201, json=_milestone_payload(number=7))
    )
    await adapter.create_project(project)
    renamed = replace(project, name="Renamed", updated_at=_now())
    respx_mock.patch("/repos/o/r/milestones/7", name="patch").mock(
        return_value=httpx.Response(
            200, json=_milestone_payload(number=7, title="Renamed")
        )
    )
    await adapter.update_project(renamed)


async def test_update_project_missing_raises(adapter: GitHubAdapter) -> None:
    project = _project()
    with pytest.raises(NotFoundError):
        await adapter.update_project(project)


async def test_archive_project_closes_milestone(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    project = _project()
    respx_mock.post("/repos/o/r/milestones", name="create").mock(
        return_value=httpx.Response(201, json=_milestone_payload(number=8))
    )
    await adapter.create_project(project)
    respx_mock.patch("/repos/o/r/milestones/8", name="close").mock(
        return_value=httpx.Response(
            200, json=_milestone_payload(number=8, state="closed")
        )
    )
    await adapter.archive_project(project.id)


async def test_archive_project_missing_raises(adapter: GitHubAdapter) -> None:
    with pytest.raises(NotFoundError):
        await adapter.archive_project(ProjectId(new_project_id()))


async def test_get_or_create_tag_creates_when_missing(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/repos/o/r/labels", name="create").mock(
        return_value=httpx.Response(
            201, json={"id": 42, "name": "bug"}
        )
    )
    tag = await adapter.get_or_create_tag("bug")
    assert tag.name == "bug"
    assert tag.id == "gh-label-42"


async def test_get_or_create_tag_idempotent(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/repos/o/r/labels", name="create").mock(
        return_value=httpx.Response(201, json={"id": 50, "name": "enhancement"})
    )
    first = await adapter.get_or_create_tag("enhancement")
    second = await adapter.get_or_create_tag("enhancement")
    assert first.id == second.id


async def test_get_or_create_tag_handles_422_race(
    adapter: GitHubAdapter, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post("/repos/o/r/labels", name="create").mock(
        return_value=httpx.Response(
            422, json={"message": "Validation Failed"}
        )
    )
    respx_mock.get("/repos/o/r/labels/raced", name="lookup").mock(
        return_value=httpx.Response(200, json={"id": 99, "name": "raced"})
    )
    tag = await adapter.get_or_create_tag("raced")
    assert tag.id == "gh-label-99"
