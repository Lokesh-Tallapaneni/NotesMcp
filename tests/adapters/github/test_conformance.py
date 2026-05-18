"""GitHubAdapter conformance against the shared StorageAdapter contract."""

from __future__ import annotations

import itertools
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest_asyncio
import respx

from notesmcp.adapters.github import GitHubAdapter
from tests.adapters._conformance import ConformanceTests

_CREATED_AT = "2026-05-17T12:00:00Z"
_UPDATED_AT = "2026-05-17T12:00:00Z"


class _NumberSource:
    def __init__(self) -> None:
        self._issues = itertools.count(1)
        self._milestones = itertools.count(1)
        self._labels = itertools.count(1)

    def next_issue(self) -> int:
        return next(self._issues)

    def next_milestone(self) -> int:
        return next(self._milestones)

    def next_label(self) -> int:
        return next(self._labels)


def _install_mocks(mock: respx.MockRouter, src: _NumberSource) -> None:
    # Auth probe
    mock.get("/repos/o/r").mock(
        return_value=httpx.Response(
            200, json={}, headers={"X-RateLimit-Remaining": "5000"}
        )
    )

    # POST /issues — autonumber
    def issue_post(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        n = src.next_issue()
        return httpx.Response(
            201,
            json={
                "number": n,
                "title": body.get("title", ""),
                "body": body.get("body", ""),
                "state": "open",
                "closed_at": None,
                "milestone": None,
                "labels": [],
                "created_at": _CREATED_AT,
                "updated_at": _UPDATED_AT,
            },
        )

    mock.post("/repos/o/r/issues").mock(side_effect=issue_post)

    # PATCH /issues/{n} — echo body + close if requested
    def issue_patch(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        path = request.url.path
        n = int(path.rsplit("/", 1)[-1])
        state = body.get("state", "open")
        return httpx.Response(
            200,
            json={
                "number": n,
                "title": body.get("title", "t"),
                "body": body.get("body", ""),
                "state": state,
                "closed_at": _UPDATED_AT if state == "closed" else None,
                "milestone": None,
                "labels": [],
                "created_at": _CREATED_AT,
                "updated_at": _UPDATED_AT,
            },
        )

    mock.patch(url__regex=r"/repos/o/r/issues/\d+").mock(side_effect=issue_patch)

    # POST /milestones — autonumber
    def milestone_post(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        n = src.next_milestone()
        return httpx.Response(
            201,
            json={
                "id": 1000 + n,
                "number": n,
                "title": body.get("title", "p"),
                "state": body.get("state", "open"),
                "created_at": _CREATED_AT,
                "updated_at": _UPDATED_AT,
            },
        )

    mock.post("/repos/o/r/milestones").mock(side_effect=milestone_post)

    # PATCH /milestones/{n} — echo body
    def milestone_patch(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        path = request.url.path
        n = int(path.rsplit("/", 1)[-1])
        return httpx.Response(
            200,
            json={
                "id": 1000 + n,
                "number": n,
                "title": body.get("title", "p"),
                "state": body.get("state", "open"),
                "created_at": _CREATED_AT,
                "updated_at": _UPDATED_AT,
            },
        )

    mock.patch(url__regex=r"/repos/o/r/milestones/\d+").mock(
        side_effect=milestone_patch
    )

    # POST /labels — track by name, 422 on duplicate
    _labels_by_name: dict[str, dict] = {}

    def label_post(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        name = body["name"]
        if name in _labels_by_name:
            return httpx.Response(422, json={"message": "already_exists"})
        lid = src.next_label()
        label: dict = {"id": lid, "name": name}
        _labels_by_name[name] = label
        return httpx.Response(201, json=label)

    mock.post("/repos/o/r/labels").mock(side_effect=label_post)

    # GET /labels/{name} — for 422-race recovery
    def label_get(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        label = _labels_by_name.get(name)
        if label is None:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json=label)

    mock.get(url__regex=r"/repos/o/r/labels/[^/]+").mock(side_effect=label_get)

    # Sync endpoints (return empty — conformance tests don't rely on sync populating data)
    mock.get("/repos/o/r/labels", params={"per_page": "100"}).mock(
        return_value=httpx.Response(200, json=[])
    )
    mock.get(
        "/repos/o/r/milestones", params={"state": "all", "per_page": "100"}
    ).mock(return_value=httpx.Response(200, json=[]))
    mock.get("/repos/o/r/issues").mock(
        return_value=httpx.Response(200, json=[])
    )


class TestGitHubConformance(ConformanceTests):
    @pytest_asyncio.fixture
    async def adapter(self, tmp_path: Path) -> AsyncIterator[GitHubAdapter]:
        src = _NumberSource()
        with respx.mock(
            base_url="https://api.github.com", assert_all_called=False
        ) as mock:
            _install_mocks(mock, src)
            ad = GitHubAdapter(
                token="ghp_test",
                owner="o",
                repo="r",
                cache_path=tmp_path / "gh.db",
            )
            await ad.open()
            try:
                yield ad
            finally:
                await ad.close()
