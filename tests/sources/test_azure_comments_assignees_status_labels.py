"""Write-through tests for new azure remote ops."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, ValidationError
from notesmcp.providers.contract import Comment
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context

_TASK_STATES = {
    "value": [
        {"name": "Active", "category": "InProgress"},
        {"name": "Closed", "category": "Completed"},
    ]
}


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> AzureSource:
    s = Settings()
    s.azure_org = "orgX"
    s.azure_project = "projectY"
    s.azure_token = SecretStr("pat_test")
    return AzureSource(source_context(cache, "azure", s))


def _install_probes(mock: respx.MockRouter) -> None:
    mock.get("/orgX/projectY/_apis/wit/fields").mock(return_value=Response(200, json={"value": []}))
    mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
        return_value=Response(200, json=_TASK_STATES)
    )


@pytest.mark.asyncio
async def test_add_comment_posts_to_comments_endpoint(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        route = mock.post(
            "/orgX/projectY/_apis/wit/workItems/42/comments",
            params={"api-version": "7.1-preview.4"},
        ).mock(
            return_value=Response(
                200,
                json={
                    "id": 1,
                    "text": "hi",
                    "createdBy": {"displayName": "Ana"},
                    "createdDate": "2026-03-01T10:00:00Z",
                },
            )
        )
        posted = await src.add_comment(external_id="42", external_url=None, body="hi")
    body = json.loads(route.calls.last.request.content)
    assert body["text"] == "hi"
    assert posted == Comment(author="Ana", body="hi", created_at="2026-03-01T10:00:00Z")


@pytest.mark.asyncio
async def test_add_comment_empty_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.add_comment(external_id="42", external_url=None, body="\t\n")


@pytest.mark.asyncio
async def test_set_assignee_patches_email(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.set_assignee(external_id="42", external_url=None, assignee="alice@example.com")
    body = json.loads(route.calls.last.request.content)
    assert body[0] == {
        "op": "add",
        "path": "/fields/System.AssignedTo",
        "value": "alice@example.com",
    }


@pytest.mark.asyncio
async def test_set_assignee_none_emits_remove(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.set_assignee(external_id="42", external_url=None, assignee=None)
    body = json.loads(route.calls.last.request.content)
    assert body[0]["op"] == "remove"
    assert body[0]["path"] == "/fields/System.AssignedTo"
    assert "value" not in body[0]


@pytest.mark.asyncio
async def test_set_remote_status_sets_system_state(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.set_remote_status(external_id="42", external_url=None, status="Active")
    body = json.loads(route.calls.last.request.content)
    assert body[0]["path"] == "/fields/System.State"
    assert body[0]["value"] == "Active"


@pytest.mark.asyncio
async def test_set_remote_status_empty_rejected(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.set_remote_status(external_id="42", external_url=None, status="  ")


@pytest.mark.asyncio
async def test_add_remote_label_merges_with_existing_tags(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        mock.get("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={"fields": {"System.Tags": "alpha; beta"}})
        )
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.add_remote_label(external_id="42", external_url=None, label="gamma")
    body = json.loads(route.calls.last.request.content)
    assert body[0] == {
        "op": "add",
        "path": "/fields/System.Tags",
        "value": "alpha; beta; gamma",
    }


@pytest.mark.asyncio
async def test_add_remote_label_existing_skips_patch(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        mock.get("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={"fields": {"System.Tags": "alpha"}})
        )
        patch_route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.add_remote_label(external_id="42", external_url=None, label="alpha")
    assert not patch_route.called


@pytest.mark.asyncio
async def test_remove_remote_label_drops_value(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        mock.get("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={"fields": {"System.Tags": "alpha; beta"}})
        )
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.remove_remote_label(external_id="42", external_url=None, label="alpha")
    body = json.loads(route.calls.last.request.content)
    assert body[0]["value"] == "beta"


@pytest.mark.asyncio
async def test_remove_last_label_emits_remove_op(cache: UnifiedCache) -> None:
    """No tags left → emit a `remove` patch instead of a blank `add`."""
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        mock.get("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={"fields": {"System.Tags": "alpha"}})
        )
        route = mock.patch("/orgX/projectY/_apis/wit/workitems/42").mock(
            return_value=Response(200, json={})
        )
        await src.remove_remote_label(external_id="42", external_url=None, label="alpha")
    body = json.loads(route.calls.last.request.content)
    assert body[0] == {"op": "remove", "path": "/fields/System.Tags"}


@pytest.mark.parametrize(
    "upn_setting,assignee_call,expected",
    [
        ("alice@org.com", "alice@org.com", True),  # exact match
        ("alice@org.com", "Alice@Org.Com", True),  # mixed case on call side
        ("Alice@ORG.com", "alice@org.COM", True),  # different case on both sides
        ("alice@org.com", "bob@org.com", False),  # genuinely different user
        ("alice@org.com", "", False),  # empty assignee never matches
        ("", "alice@org.com", False),  # unset upn never matches
    ],
)
def test_identity_matches_case_insensitive_upn(
    upn_setting: str, assignee_call: str, expected: bool, tmp_path
) -> None:
    """Azure UPN comparison is canonically case-insensitive — must mirror the
    sync-side rule so set_assignee's immediate `assigned_to_me` flip agrees
    with the next full sync."""
    s = Settings()
    s.azure_org = "orgX"
    s.azure_project = "projectY"
    s.azure_token = SecretStr("pat_test")
    s.azure_upn = upn_setting

    import asyncio

    async def _go():
        c = make_cache(str(tmp_path / "id.db"))
        await c.open()
        await c.migrate()
        try:
            src = AzureSource(source_context(c, "azure", s))
            assert src.identity_matches(assignee_call) is expected
        finally:
            await c.close()

    asyncio.run(_go())


@pytest.mark.asyncio
async def test_add_remote_label_rejects_semicolon(cache: UnifiedCache) -> None:
    """Azure tags use ';' as the separator — banning it on input keeps
    _read_tags / write round-trip lossless."""
    src = _make_source(cache)
    with pytest.raises(ValidationError):
        await src.add_remote_label(external_id="42", external_url=None, label="a;b")


@pytest.mark.asyncio
async def test_comment_500_raises(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_probes(mock)
        mock.post(
            "/orgX/projectY/_apis/wit/workItems/42/comments",
            params={"api-version": "7.1-preview.4"},
        ).mock(return_value=Response(500))
        with pytest.raises(AdapterError):
            await src.add_comment(external_id="42", external_url=None, body="hi")
