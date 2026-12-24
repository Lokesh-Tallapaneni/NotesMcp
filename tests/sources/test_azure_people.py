"""Azure lists every team's members and turns mentions into identity links both ways."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.sources.azure.source import AzureSource
from tests.databases import make_cache
from tests.providers._context import source_context

_GUID_A = "3b5f0c34-4aec-4bf4-8708-1d36f0dbc468"
_GUID_B = "8c8c7d32-6b1b-47f4-b2e9-30b477b5ab3d"
_TEAMS = "/orgX/_apis/projects/projectY/teams"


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


def _member(guid: str, name: str, unique: str, *, group: bool = False) -> dict:
    return {
        "identity": {"id": guid, "displayName": name, "uniqueName": unique, "isContainer": group}
    }


def _install(mock: respx.MockRouter) -> None:
    mock.get("/orgX/projectY/_apis/wit/fields").mock(return_value=Response(200, json={"value": []}))
    mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
        return_value=Response(200, json={"value": [{"name": "Closed", "category": "Completed"}]})
    )
    mock.get(_TEAMS).mock(return_value=Response(200, json={"value": [{"id": "t1"}, {"id": "t2"}]}))
    mock.get(f"{_TEAMS}/t1/members").mock(
        return_value=Response(
            200,
            json={
                "value": [
                    _member(_GUID_A, "Asha K", "asha@example.com"),
                    _member("g0", "Readers", "[projectY]\\Readers", group=True),
                ]
            },
        )
    )
    mock.get(f"{_TEAMS}/t2/members").mock(
        return_value=Response(
            200,
            json={
                "value": [
                    _member(_GUID_A, "Asha K", "asha@example.com"),
                    _member(_GUID_B, "Bo", "bo@example.com"),
                ]
            },
        )
    )


async def test_list_people_merges_teams_and_drops_groups(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install(mock)
        people = await src.list_people(project_external_id="orgX/projectY")
    assert [(p.person_id, p.display_name, p.native_id) for p in people] == [
        ("asha@example.com", "Asha K", _GUID_A),
        ("bo@example.com", "Bo", _GUID_B),
    ]


async def test_comment_mention_becomes_identity_link_and_reads_back(
    cache: UnifiedCache,
) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install(mock)
        route = mock.post(
            "/orgX/projectY/_apis/wit/workItems/42/comments",
            params={"api-version": "7.1-preview.4"},
        ).mock(
            side_effect=lambda req: Response(
                200,
                json={
                    "id": 1,
                    "text": json.loads(req.content)["text"],
                    "createdBy": {"displayName": "Me"},
                    "createdDate": "2026-12-09T10:00:00Z",
                },
            )
        )
        posted = await src.add_comment(
            external_id="42", external_url=None, body="cc @[Asha K](person:asha@example.com)"
        )
    sent = json.loads(route.calls.last.request.content)["text"]
    assert sent == f'cc <a href="#" data-vss-mention="version:2.0,{_GUID_A}">@Asha K</a>'
    assert posted.body == "cc @[Asha K](person:asha@example.com)"


async def test_unknown_identity_link_reads_as_plain_name(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install(mock)
        mock.get(
            "/orgX/projectY/_apis/wit/workItems/42/comments",
            params={"api-version": "7.1-preview.4"},
        ).mock(
            return_value=Response(
                200,
                json={
                    "comments": [
                        {
                            "text": '<a href="#" data-vss-mention="version:2.0,ffff">@Gone</a> hi',
                            "createdBy": {"displayName": "Me"},
                            "createdDate": "2026-12-09",
                        }
                    ]
                },
            )
        )
        comments = await src.list_comments(external_id="42", external_url=None, limit=5)
    assert comments[0].body == "@Gone hi"


def _install_types(mock: respx.MockRouter) -> None:
    mock.get("/orgX/projectY/_apis/wit/fields").mock(return_value=Response(200, json={"value": []}))
    mock.get("/orgX/projectY/_apis/wit/workitemtypes/Task/states").mock(
        return_value=Response(200, json={"value": [{"name": "Closed", "category": "Completed"}]})
    )


def _teams_page(request: httpx.Request, *, honour_skip: bool) -> Response:
    skip = int(request.url.params.get("$skip", "0")) if honour_skip else 0
    teams = [{"id": f"t{n}"} for n in range(150)][skip : skip + 100]
    return Response(200, json={"value": teams})


async def test_a_long_team_list_is_read_page_by_page(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_types(mock)
        mock.get(_TEAMS).mock(side_effect=lambda r: _teams_page(r, honour_skip=True))
        members = mock.get(url__regex=rf"{_TEAMS}/t\d+/members").mock(
            return_value=Response(200, json={"value": []})
        )
        await src.list_people(project_external_id="orgX/projectY")
    asked = {str(c.request.url.path).split("/")[-2] for c in members.calls}
    assert len(asked) == 150


@pytest.mark.timeout(10)
async def test_an_endpoint_that_ignores_skip_stops_instead_of_looping(cache: UnifiedCache) -> None:
    """The same full page again means $skip was ignored; reading on would never end."""
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_types(mock)
        mock.get(_TEAMS).mock(side_effect=lambda r: _teams_page(r, honour_skip=False))
        with pytest.raises(AdapterError, match="repeats"):
            await src.list_people(project_external_id="orgX/projectY")


async def test_reading_tags_asks_only_for_the_tags_field(cache: UnifiedCache) -> None:
    """A query written into the path was dropped when the client added api-version."""
    src = _make_source(cache)
    with respx.mock(base_url="https://dev.azure.com", assert_all_called=False) as mock:
        _install_types(mock)
        route = mock.get("/orgX/projectY/_apis/wit/workitems/5").mock(
            return_value=Response(200, json={"fields": {"System.Tags": "a; b"}})
        )
        assert await src._read_tags("5") == ["a", "b"]
    assert route.calls.last.request.url.params.get("fields") == "System.Tags"
