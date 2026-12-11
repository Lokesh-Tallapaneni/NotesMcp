"""Syncing one source drives the real source through the aggregator, and its status reads back.

Ported from ``tests/mcp_server/test_{github,notion,azure,todoist}_tools.py``, which drove the same
handlers through the single-backend ``ItemService`` and the legacy adapters.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import NotConfiguredError
from notesmcp.credentials.store import CredentialStore
from notesmcp.services.guards import UnknownSourceError
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.github.source import GitHubSource
from notesmcp.sources.local.source import LocalSource
from notesmcp.sources.notion.source import NotionSource
from notesmcp.sources.todoist.source import TodoistSource
from notesmcp.web.api.sources import get_source
from tests.databases import make_cache
from tests.providers._context import source_context
from tests.sources.test_azure_source import _TASK_STATES, _WORK_ITEM
from tests.sources.test_github_source import _ISSUE
from tests.sources.test_notion_source import _PAGE
from tests.sources.test_todoist_source import _TASK, _sync_response


def _github(cache: UnifiedCache) -> GitHubSource:
    settings = Settings()
    settings.github_token = SecretStr("ghp_test")
    settings.github_owners = "owner"
    return GitHubSource(source_context(cache, "github", settings))


@contextmanager
def _github_upstream() -> Iterator[None]:
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/users/owner").mock(return_value=Response(200, json={"type": "User"}))
        mock.get("/users/owner/repos").mock(
            return_value=Response(200, json=[{"full_name": "owner/repo"}])
        )
        mock.get("/repos/owner/repo/issues").mock(return_value=Response(200, json=[_ISSUE]))
        yield


def _notion(cache: UnifiedCache) -> NotionSource:
    settings = Settings()
    settings.notion_token = SecretStr("secret_test")
    settings.notion_database_id = "db-123"
    return NotionSource(source_context(cache, "notion", settings))


@contextmanager
def _notion_upstream() -> Iterator[None]:
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.post("/v1/databases/db-123/query").mock(
            return_value=Response(200, json={"results": [_PAGE], "has_more": False})
        )
        yield


def _azure(cache: UnifiedCache) -> AzureSource:
    settings = Settings()
    settings.azure_org = "orgX"
    settings.azure_project = "projectY"
    settings.azure_token = SecretStr("pat_test")
    return AzureSource(source_context(cache, "azure", settings))


@contextmanager
def _azure_upstream() -> Iterator[None]:
    base = "/orgX/projectY/_apis/wit"
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        mock.get(f"{base}/fields").mock(return_value=Response(200, json={"value": []}))
        mock.get(f"{base}/workitemtypes/Task/states").mock(
            return_value=Response(200, json=_TASK_STATES)
        )
        mock.post(f"{base}/wiql").mock(
            return_value=Response(
                200, json={"asOf": "2099-01-01T00:00:00Z", "workItems": [{"id": 42}]}
            )
        )
        mock.get(f"{base}/workitems").mock(return_value=Response(200, json={"value": [_WORK_ITEM]}))
        yield


def _todoist(cache: UnifiedCache) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    return TodoistSource(source_context(cache, "todoist", settings))


@contextmanager
def _todoist_upstream() -> Iterator[None]:
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json=_sync_response([_TASK])))
        yield


_SYSTEMS: dict[str, tuple[Callable[[UnifiedCache], Any], Callable[[], Any]]] = {
    "github": (_github, _github_upstream),
    "notion": (_notion, _notion_upstream),
    "azure": (_azure, _azure_upstream),
    "todoist": (_todoist, _todoist_upstream),
}


@pytest.fixture
async def cache(tmp_path: Any) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _service(cache: UnifiedCache, sources: dict[str, Any]) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources={"local": LocalSource(source_context(cache, "local")), **sources},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


@pytest.mark.parametrize("name", sorted(_SYSTEMS))
async def test_a_sync_syncs_the_real_source(cache: UnifiedCache, name: str) -> None:
    make, upstream = _SYSTEMS[name]
    svc = _service(cache, {name: make(cache)})
    with upstream():
        result = await svc.sync_source(name)
    assert result.outcome == "ok"
    assert result.items_upserted == 1
    assert isinstance(result.duration_ms, int)


@pytest.mark.parametrize("name", sorted(_SYSTEMS))
async def test_the_source_read_reports_what_the_sync_cached(cache: UnifiedCache, name: str) -> None:
    make, upstream = _SYSTEMS[name]
    svc = _service(cache, {name: make(cache)})
    with upstream():
        await svc.sync_source(name)
    status = (await get_source(svc, name)).model_dump()
    assert status["name"] == name
    assert status["items_total"] == 1
    assert status["last_sync_at"] is not None
    assert status["error"] is None


@pytest.mark.parametrize("name", sorted(_SYSTEMS))
async def test_the_source_read_refuses_a_source_that_is_not_configured(
    cache: UnifiedCache, name: str
) -> None:
    svc = _service(cache, {})
    with pytest.raises(NotConfiguredError) as raised:
        await get_source(svc, name)
    assert raised.value.source == name


async def test_no_source_is_named_blob(cache: UnifiedCache) -> None:
    svc = _service(cache, {})
    with pytest.raises(NotConfiguredError) as raised:
        await svc.sync_source("blob")
    assert raised.value.source == "blob"
    with pytest.raises(UnknownSourceError):
        await get_source(svc, "blob")
