"""get_comments: the provider comment thread for an item, one test per provider plus refusals."""

from __future__ import annotations

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, NotFoundError, ValidationError
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.azure.source import AzureSource
from notesmcp.sources.github.source import GitHubSource
from notesmcp.sources.local.source import LocalSource
from notesmcp.sources.notion.source import NotionSource
from notesmcp.sources.todoist.source import TodoistSource
from tests.providers._context import source_context


def _settings() -> Settings:
    s = Settings()
    s.github_token = SecretStr("ghp_test")
    s.github_owners = "acme"
    s.azure_org = "orgX"
    s.azure_project = "projectY"
    s.azure_token = SecretStr("pat")
    s.notion_token = SecretStr("secret")
    s.notion_database_id = "db-123"
    s.todoist_token = SecretStr("td-token")
    return s


@pytest.fixture
async def svc():
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = _settings()
    service = AggregatorService(
        cache=cache,
        sources={
            "local": LocalSource(source_context(cache, "local")),
            "github": GitHubSource(source_context(cache, "github", settings)),
            "azure": AzureSource(source_context(cache, "azure", settings)),
            "notion": NotionSource(source_context(cache, "notion", settings)),
            "todoist": TodoistSource(source_context(cache, "todoist", settings)),
        },
        settings=settings,
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    yield service
    await cache.close()


async def _seed(svc: AggregatorService, source: str, external_id: str, url: str | None) -> str:
    item_id = f"01{source.upper()}ITEM000000000000000"[:26]
    await svc.cache.upsert_item(
        id=item_id, source=source, external_id=external_id, title="t", external_url=url
    )
    return item_id


async def test_github_comments_oldest_first(svc: AggregatorService) -> None:
    item = await _seed(svc, "github", "acme/web#7", "https://github.com/acme/web/issues/7")
    comments = [
        {"user": {"login": "sam"}, "body": "first", "created_at": "2026-01-01T00:00:00Z"},
        {"user": None, "body": "ghost", "created_at": "2026-01-02T00:00:00Z"},
    ]
    with respx.mock(base_url="https://api.github.com") as mock:
        route = mock.get("/repos/acme/web/issues/7/comments").mock(
            return_value=Response(200, json=comments)
        )
        found = await svc.comments(item)  # type: ignore[arg-type]
    assert route.called
    assert [(c.author, c.body) for c in found] == [("sam", "first"), ("unknown", "ghost")]


async def test_github_missing_issue_is_not_found_and_errors_surface(svc: AggregatorService) -> None:
    item = await _seed(svc, "github", "acme/web#8", "https://github.com/acme/web/issues/8")
    with respx.mock(base_url="https://api.github.com") as mock:
        mock.get("/repos/acme/web/issues/8/comments").mock(return_value=Response(404))
        with pytest.raises(NotFoundError):
            await svc.comments(item)  # type: ignore[arg-type]
        mock.get("/repos/acme/web/issues/8/comments").mock(return_value=Response(500))
        with pytest.raises(AdapterError):
            await svc.comments(item)  # type: ignore[arg-type]


async def test_azure_comments_strip_html(svc: AggregatorService) -> None:
    item = await _seed(svc, "azure", "1117", None)
    payload = {
        "comments": [
            {
                "createdBy": {"displayName": "Priya"},
                "text": "<div>Looks <b>good</b></div>",
                "createdDate": "2026-02-01T00:00:00Z",
            }
        ]
    }
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        mock.get("/orgX/projectY/_apis/wit/fields").mock(
            return_value=Response(200, json={"value": []})
        )
        mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
            return_value=Response(200, json={"value": []})
        )
        mock.get("/orgX/projectY/_apis/wit/workItems/1117/comments").mock(
            return_value=Response(200, json=payload)
        )
        found = await svc.comments(item)  # type: ignore[arg-type]
    assert [(c.author, c.body) for c in found] == [("Priya", "Looks good")]


async def test_notion_comments_and_missing_capability(svc: AggregatorService) -> None:
    item = await _seed(svc, "notion", "page-1", None)
    payload = {
        "results": [
            {
                "created_by": {"id": "u1"},
                "rich_text": [{"plain_text": "Hello "}, {"plain_text": "there"}],
                "created_time": "2026-03-01T00:00:00Z",
            }
        ]
    }
    with respx.mock(base_url="https://api.notion.com", assert_all_called=False) as mock:
        mock.get("/v1/databases/db-123").mock(
            return_value=Response(200, json={"properties": {"Name": {"type": "title"}}})
        )
        mock.get("/v1/comments").mock(return_value=Response(200, json=payload))
        found = await svc.comments(item)  # type: ignore[arg-type]
        assert [(c.author, c.body) for c in found] == [("u1", "Hello there")]
        mock.get("/v1/comments").mock(return_value=Response(403))
        with pytest.raises(AdapterError, match="read comments"):
            await svc.comments(item)  # type: ignore[arg-type]


async def test_todoist_comments(svc: AggregatorService) -> None:
    item = await _seed(svc, "todoist", "task-9", None)
    payload = {"results": [{"posted_uid": "42", "content": "call back", "posted_at": "2026-04-01"}]}
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": []}))
        route = mock.get("/api/v1/comments").mock(return_value=Response(200, json=payload))
        found = await svc.comments(item)  # type: ignore[arg-type]
    assert dict(route.calls.last.request.url.params)["task_id"] == "task-9"
    assert [(c.author, c.body) for c in found] == [("42", "call back")]


async def test_local_items_have_no_comments_and_unknown_items_are_refused(
    svc: AggregatorService,
) -> None:
    note = await svc.add_item(title="mine")
    assert await svc.comments(note.id) == []
    with pytest.raises(NotFoundError):
        await svc.comments("01NOSUCHITEM000000000000")  # type: ignore[arg-type]


async def test_a_source_without_comment_support_is_refused(svc: AggregatorService) -> None:
    item = await _seed(svc, "github", "acme/web#1", "https://github.com/acme/web/issues/1")
    svc._sources["github"] = LocalSource(source_context(svc.cache, "local"))  # type: ignore[assignment]
    with pytest.raises(ValidationError):
        await svc.comments(item)  # type: ignore[arg-type]


async def test_todoist_comments_are_the_newest_with_author_names(svc: AggregatorService) -> None:
    item = await _seed(svc, "todoist", "task-9", None)

    def page(n: int, cursor: str | None) -> Response:
        rows = [
            {"posted_uid": "7", "content": f"c{n}-{i}", "posted_at": "2026-04-01"} for i in range(3)
        ]
        return Response(200, json={"results": rows, "next_cursor": cursor})

    people = {
        "user": {"id": "1", "full_name": "Me"},
        "collaborators": [{"id": "7", "full_name": "Ana"}],
    }
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": [], **people}))
        route = mock.get("/api/v1/comments").mock(side_effect=[page(1, "k2"), page(2, None)])
        found = await svc.comments(item, limit=4)  # type: ignore[arg-type]
    assert [c.body for c in found] == ["c1-2", "c2-0", "c2-1", "c2-2"]
    assert {c.author for c in found} == {"Ana"}
    assert route.calls[1].request.url.params["cursor"] == "k2"


async def test_azure_comments_are_newest_first_on_the_wire_and_decoded(
    svc: AggregatorService,
) -> None:
    item = await _seed(svc, "azure", "1117", None)
    newest_first = {
        "comments": [
            {
                "createdBy": {"displayName": "B"},
                "text": "<p>R&amp;D</p><p>next</p>",
                "createdDate": "2",
            },
            {"createdBy": {"displayName": "A"}, "text": "a<br/>b", "createdDate": "1"},
        ]
    }
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        mock.get("/orgX/projectY/_apis/wit/fields").mock(
            return_value=Response(200, json={"value": []})
        )
        mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
            return_value=Response(200, json={"value": []})
        )
        route = mock.get("/orgX/projectY/_apis/wit/workItems/1117/comments").mock(
            return_value=Response(200, json=newest_first)
        )
        found = await svc.comments(item)  # type: ignore[arg-type]
    assert route.calls.last.request.url.params["order"] == "desc"
    assert [(c.author, c.body) for c in found] == [("A", "a\nb"), ("B", "R&D\nnext")]
