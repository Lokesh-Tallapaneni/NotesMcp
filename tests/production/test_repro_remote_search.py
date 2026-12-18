"""Reproduction for production-deployment-plan P31: find items that were never synced."""

from __future__ import annotations

import asyncio
import json

import pytest
import respx
from httpx import Response
from pydantic import SecretStr
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.scope import Actor, ScopeError, acting_as
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.github.source import GitHubSource
from notesmcp.sources.local.source import LocalSource
from notesmcp.sources.notion.source import NotionSource
from notesmcp.web.app import create_app
from tests.databases import make_cache
from tests.providers._context import source_context

HEADERS = {"X-Requested-With": "NotesMCP"}


def _settings() -> Settings:
    s = Settings()
    s.github_token = SecretStr("ghp_test")
    s.github_owners = "acme"
    s.azure_org = "orgX"
    s.azure_project = "projectY"
    s.azure_token = SecretStr("pat")
    s.notion_token = SecretStr("secret")
    s.notion_database_id = "db-123"
    return s


async def _service(names: list[str]) -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = _settings()
    store = CredentialStore(cache=cache, master_key=None)
    factories = {
        "local": lambda: LocalSource(source_context(cache, "local")),
        "github": lambda: GitHubSource(source_context(cache, "github", settings)),
        "azure": lambda: AzureSource(source_context(cache, "azure", settings)),
        "notion": lambda: NotionSource(source_context(cache, "notion", settings)),
    }
    sources = {name: factories[name]() for name in names}
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


@pytest.fixture
async def svc():
    service = await _service(["local", "github", "azure", "notion"])
    yield service
    await service.cache.close()


def _github_routes(mock: respx.MockRouter) -> None:
    mock.get("/users/acme").mock(return_value=Response(200, json={"type": "Organization"}))
    mock.get("/search/issues").mock(
        return_value=Response(
            200,
            json={
                "total_count": 1,
                "items": [
                    {
                        "number": 77,
                        "title": "Crash when exporting",
                        "html_url": "https://github.com/acme/web/issues/77",
                        "state": "open",
                        "repository_url": "https://api.github.com/repos/acme/web",
                    }
                ],
            },
        )
    )


def _azure_routes(mock: respx.MockRouter) -> None:
    mock.get("/orgX/projectY/_apis/wit/fields").mock(return_value=Response(200, json={"value": []}))
    mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
        return_value=Response(200, json={"value": []})
    )
    mock.post("/orgX/projectY/_apis/wit/wiql").mock(
        return_value=Response(
            200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 1117}]}
        )
    )
    mock.get("/orgX/projectY/_apis/wit/workitems").mock(
        return_value=Response(
            200,
            json={
                "value": [
                    {
                        "id": 1117,
                        "fields": {
                            "System.Title": "Export fails on large reports",
                            "System.State": "Active",
                            "System.CreatedDate": "2026-01-01T00:00:00Z",
                            "System.ChangedDate": "2026-01-02T00:00:00Z",
                        },
                        "relations": [],
                    }
                ]
            },
        )
    )


def _notion_routes(mock: respx.MockRouter) -> None:
    mock.get("/v1/databases/db-123").mock(
        return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
    )
    mock.post("/v1/search").mock(
        return_value=Response(
            200,
            json={
                "results": [
                    {
                        "object": "page",
                        "id": "page-in-db",
                        "url": "https://www.notion.so/page-in-db",
                        "parent": {"type": "database_id", "database_id": "db-123"},
                        "properties": {
                            "Name": {"type": "title", "title": [{"plain_text": "Export spec"}]}
                        },
                    },
                    {
                        "object": "page",
                        "id": "elsewhere",
                        "url": "https://www.notion.so/elsewhere",
                        "parent": {"type": "database_id", "database_id": "other-db"},
                        "properties": {
                            "Name": {"type": "title", "title": [{"plain_text": "Not ours"}]}
                        },
                    },
                ],
                "has_more": False,
            },
        )
    )


async def test_p31_finds_unsynced_items_in_every_provider(svc: AggregatorService) -> None:
    with (
        respx.mock(base_url="https://api.github.com", assert_all_called=False) as gh,
        respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as az,
        respx.mock(base_url="https://api.notion.com", assert_all_called=False) as nt,
    ):
        _github_routes(gh)
        _azure_routes(az)
        _notion_routes(nt)
        result = await svc.remote_search("export", limit=5, timeout_secs=5)
    by_source = {h.source: h for h in result.hits}
    assert by_source["github"].external_id == "acme/web#77"
    assert by_source["github"].url == "https://github.com/acme/web/issues/77"
    assert by_source["azure"].external_id == "1117" and by_source["azure"].title.startswith(
        "Export"
    )
    assert by_source["notion"].external_id == "page-in-db"
    assert {h.external_id for h in result.hits if h.source == "notion"} == {"page-in-db"}
    assert result.sources == {"github": "ok", "azure": "ok", "notion": "ok"}


async def test_p31_hits_already_in_the_cache_are_not_reported(svc: AggregatorService) -> None:
    await svc.cache.upsert_item(
        id="have", source="github", external_id="acme/web#77", title="Crash when exporting"
    )
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as gh:
        _github_routes(gh)
        result = await svc.remote_search("export", limit=5, timeout_secs=5, only=["github"])
    assert result.hits == []


async def test_p31_a_slow_provider_times_out_without_hiding_the_others() -> None:
    svc = await _service(["local", "github", "azure"])
    try:
        with (
            respx.mock(base_url="https://api.github.com", assert_all_called=False) as gh,
            respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as az,
        ):
            _azure_routes(az)

            async def never(request):  # type: ignore[no-untyped-def]
                await asyncio.sleep(30)

            gh.get("/users/acme").mock(return_value=Response(200, json={"type": "Organization"}))
            gh.get("/search/issues").mock(side_effect=never)
            result = await svc.remote_search("export", limit=5, timeout_secs=0.4)
        assert result.sources["github"] == "timeout"
        assert result.sources["azure"] == "ok"
        assert [h.source for h in result.hits] == ["azure"]
    finally:
        await svc.cache.close()


async def test_p31_sources_close_to_their_rate_limit_are_skipped(svc: AggregatorService) -> None:
    svc.sources["github"]._client._ratelimit_remaining = 1  # below the configured floor
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as gh:
        route = gh.get("/search/issues").mock(return_value=Response(200, json={"items": []}))
        result = await svc.remote_search("export", limit=5, timeout_secs=2, only=["github"])
    assert result.sources["github"] == "skipped_ratelimit"
    assert not route.called


async def test_p31_import_turns_a_hit_into_a_normal_item(svc: AggregatorService) -> None:
    issue = {
        "id": 1,
        "number": 77,
        "html_url": "https://github.com/acme/web/issues/77",
        "title": "Crash when exporting",
        "body": "details",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-02T00:00:00Z",
        "pull_request": None,
    }
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as gh:
        gh.get("/repos/acme/web/issues/77").mock(return_value=Response(200, json=issue))
        item_id = await svc.import_remote("github", "acme/web#77")
    row = await svc.cache.get_item_row(item_id)
    assert row is not None and row["title"] == "Crash when exporting" and row["body"] == "details"
    assert row["external_id"] == "acme/web#77"
    assert [r["id"] for r in await svc.cache.search_item_rows("exporting")] == [item_id]


async def test_p31_import_needs_a_write_key(svc: AggregatorService) -> None:
    with acting_as(Actor(prefix="r", label="reader", scope="read")), pytest.raises(ScopeError):
        await svc.import_remote("github", "acme/web#77")


def test_p31_search_route_only_goes_remote_when_the_index_has_nothing() -> None:
    service = asyncio.run(_service(["local", "github"]))
    client = TestClient(create_app(service=service))
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as gh:
        _github_routes(gh)
        empty = client.get("/api/v1/queries/find-items?q=export", headers=HEADERS).json()
        assert [h["external_id"] for h in empty["remote_hits"]] == ["acme/web#77"]
        assert empty["remote_hits"][0]["synced"] is False
        assert empty["remote_status"]["github"] == "ok"

        client.post("/api/v1/items", json={"title": "export plan"}, headers=HEADERS)
        found = client.get("/api/v1/queries/find-items?q=export", headers=HEADERS).json()
        assert found["remote_hits"] == [] and len(found["items"]) == 1

        forced = client.get(
            "/api/v1/queries/find-items?q=export&remote=always", headers=HEADERS
        ).json()
        assert len(forced["remote_hits"]) == 1
        off = client.get("/api/v1/queries/find-items?q=zzzz&remote=off", headers=HEADERS).json()
        assert off["remote_hits"] == []


def test_p31_import_route_creates_the_item() -> None:
    service = asyncio.run(_service(["local", "github"]))
    client = TestClient(create_app(service=service))
    issue = {
        "id": 1,
        "number": 77,
        "html_url": "https://github.com/acme/web/issues/77",
        "title": "Crash when exporting",
        "body": "",
        "state": "open",
        "assignees": [],
        "labels": [],
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-02T00:00:00Z",
        "pull_request": None,
    }
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as gh:
        gh.get("/repos/acme/web/issues/77").mock(return_value=Response(200, json=issue))
        r = client.post(
            "/api/v1/items/import",
            json={"source": "github", "external_id": "acme/web#77"},
            headers=HEADERS,
        )
        again = client.post(
            "/api/v1/items/import",
            json={"source": "github", "external_id": "acme/web#77"},
            headers=HEADERS,
        )
    made = json.loads(r.text)
    assert r.status_code == 201, r.text
    assert r.headers["location"] == f"/api/v1/items/{made['id']}"
    assert made["title"] == "Crash when exporting"
    # A second import of the same issue is the same item, not a new one.
    assert again.status_code == 200 and again.json()["id"] == made["id"]
    # The import is a write, so it lives with the items, not among the read queries.
    old = client.post(
        "/api/v1/queries/import-remote",
        json={"source": "github", "external_id": "acme/web#77"},
        headers=HEADERS,
    )
    assert old.status_code == 404


def _todoist_service() -> AggregatorService:
    from notesmcp.sources.todoist.source import TodoistSource

    async def build() -> AggregatorService:
        cache = make_cache(":memory:")
        await cache.open()
        await cache.migrate()
        settings = _settings()
        settings.todoist_token = SecretStr("td-token")
        return AggregatorService(
            cache=cache,
            sources={"todoist": TodoistSource(source_context(cache, "todoist", settings))},
            settings=settings,
            credential_store=CredentialStore(cache=cache, master_key=None),
        )

    return asyncio.run(build())


def test_p31_todoist_task_search_uses_the_filter_endpoint_and_imports() -> None:
    service = _todoist_service()
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": []}))  # auth probe
        route = mock.get("/api/v1/tasks/filter").mock(
            return_value=Response(
                200,
                json={
                    "results": [
                        {"id": "task-9", "content": "Renew passport", "project_id": "p1"},
                    ],
                    "next_cursor": None,
                },
            )
        )
        found = asyncio.run(service.remote_search("passport", limit=5, timeout_secs=5))
        assert dict(route.calls.last.request.url.params) == {
            "query": "search: passport",
            "limit": "5",
        }
        assert [(h.source, h.external_id, h.title) for h in found.hits] == [
            ("todoist", "task-9", "Renew passport")
        ]
        assert found.hits[0].url == "https://app.todoist.com/app/task/task-9"

        mock.get("/api/v1/tasks/task-9").mock(
            return_value=Response(
                200,
                json={
                    "id": "task-9",
                    "content": "Renew passport",
                    "description": "bring photos",
                    "checked": False,
                    "completed_at": None,
                    "project_id": None,
                    "labels": [],
                    "priority": 1,
                    "added_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-02T00:00:00Z",
                    "parent_id": None,
                },
            )
        )
        item_id = asyncio.run(service.import_remote("todoist", "task-9"))
    row = asyncio.run(service.cache.get_item_row(item_id))
    assert row is not None and row["title"] == "Renew passport" and row["body"] == "bring photos"
    assert row["external_id"] == "task-9" and row["done"] == 0


def test_p31_todoist_search_failure_is_reported_not_raised() -> None:
    service = _todoist_service()
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": []}))
        mock.get("/api/v1/tasks/filter").mock(return_value=Response(400, json={}))
        found = asyncio.run(service.remote_search("x", limit=5, timeout_secs=5))
    assert found.hits == [] and found.sources == {"todoist": "error"}
