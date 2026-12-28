"""A key's action list hides tools on MCP and refuses the same actions over REST."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable

import pytest
from veloce import TestClient, Veloce
from veloce.contrib.mcp.server import MCPServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.mcp_surface import mcp_mount_options
from notesmcp.security import api_keys as ak
from notesmcp.security.actions import all_action_names, expand_groups
from notesmcp.security.scope import acting_as
from notesmcp.web.app import create_app
from tests._sign_in_kinds import KINDS, SignInKind, key_of, sign_in_token
from tests.mcp_server._helpers import McpToolError, list_tool_names, make_service, mcp_call
from tests.mcp_server.test_stdio_identity import _initialized

H = {"Content-Type": "application/json"}


async def _mint(
    svc: AggregatorService, *, groups: Iterable[str] | None, fenced_to: str | None = None
) -> tuple[Veloce, str]:
    app = create_app(service=svc)
    minted = await ak.mint(
        svc.cache,
        label="bot",
        projects=[(fenced_to, "write")] if fenced_to else (),
        actions=None if groups is None else expand_groups(groups),
        known_actions=all_action_names(app),
    )
    return app, minted.token


async def _listed(svc: AggregatorService, app: Veloce, token: str) -> set[str]:
    key = await key_of(svc.cache, token)
    server = MCPServer(app, tool_filter=mcp_mount_options(Settings())["tool_filter"])
    with acting_as(await ak.key_actor(svc.cache, key)):
        return await list_tool_names(await _initialized(server))


def _client(app: Veloce, token: str) -> TestClient:
    # TestClient runs its own event loop, so the REST tests are plain functions.
    client = TestClient(app)
    client._base_headers["Authorization"] = f"Bearer {token}"
    return client


@pytest.mark.parametrize("kind", KINDS)
async def test_hidden_tool_absent_from_list(kind: SignInKind) -> None:
    svc = await make_service()
    token = await sign_in_token(svc.cache, kind, actions=expand_groups([]))
    names = await _listed(svc, create_app(service=svc), token)
    assert "find_items" in names
    assert "create_item" not in names
    assert "send_message" not in names


@pytest.mark.parametrize("kind", KINDS)
async def test_hidden_tool_refused_on_call(kind: SignInKind) -> None:
    svc = await make_service()
    app = create_app(service=svc)
    key = await key_of(svc.cache, await sign_in_token(svc.cache, kind, actions=expand_groups([])))
    server = await _initialized(
        MCPServer(app, tool_filter=mcp_mount_options(Settings())["tool_filter"])
    )
    with acting_as(await ak.key_actor(svc.cache, key)), pytest.raises(McpToolError):
        await mcp_call(server, "create_item", title="sneaky")
    assert await svc.cache.count_item_rows() == 0


def test_same_action_refused_over_rest() -> None:
    svc = asyncio.run(make_service())
    item = asyncio.run(svc.add_item(title="t", is_task=True))
    client = _client(*asyncio.run(_mint(svc, groups=["edit_items"])))
    created = client.post("/api/v1/items", json={"title": "fine"}, headers=H)
    assert created.status_code == 201, created.text
    done = client.patch(f"/api/v1/items/{item.id}", json={"done": True}, headers=H)
    assert (done.status_code, done.json()["code"]) == (403, "action_not_allowed")
    assert done.json()["details"] == {"action": "complete_item"}


def test_complete_only_key_completes_but_cannot_retitle() -> None:
    svc = asyncio.run(make_service())
    item = asyncio.run(svc.add_item(title="t", is_task=True))
    client = _client(*asyncio.run(_mint(svc, groups=["complete"])))
    both = client.patch(f"/api/v1/items/{item.id}", json={"done": True, "title": "x"}, headers=H)
    assert both.status_code == 403
    done = client.patch(f"/api/v1/items/{item.id}", json={"done": True}, headers=H)
    assert done.status_code == 200, done.text


def test_ui_read_models_allowed_with_read_group() -> None:
    svc = asyncio.run(make_service())
    client = _client(*asyncio.run(_mint(svc, groups=[])))
    assert client.get("/api/ui/today/view").status_code == 200
    assert client.get("/api/v1/queries/agent-context").status_code == 200


def test_server_wide_route_looks_missing_to_fenced_key() -> None:
    svc = asyncio.run(make_service())
    acme = asyncio.run(svc.create_project("Acme"))
    client = _client(*asyncio.run(_mint(svc, groups=None, fenced_to=str(acme.id))))
    r = client.get("/api/v1/sources")
    assert (r.status_code, r.json()["code"]) == (404, "not_found")


@pytest.mark.parametrize("kind", KINDS)
async def test_server_wide_tool_hidden_from_fenced_key(kind: SignInKind) -> None:
    svc = await make_service()
    acme = await svc.create_project("Acme")
    token = await sign_in_token(svc.cache, kind, projects=[(str(acme.id), "write")])
    names = await _listed(svc, create_app(service=svc), token)
    assert "list_sources" not in names
    assert "find_items" in names


async def test_key_without_action_list_sees_todays_set() -> None:
    svc = await make_service()
    keyed = await _listed(svc, *await _mint(svc, groups=None))
    unfiltered = await list_tool_names(await _initialized(MCPServer(create_app(service=svc))))
    assert keyed == unfiltered


def test_agent_context_names_what_a_fenced_key_reaches() -> None:
    svc = asyncio.run(make_service())
    acme = asyncio.run(svc.create_project("Acme"))
    client = _client(*asyncio.run(_mint(svc, groups=["comments"], fenced_to=str(acme.id))))
    briefing = client.get("/api/v1/queries/agent-context").json()
    limits = briefing["limits"]
    assert limits["projects"] == [{"project_id": str(acme.id), "path": "Acme", "access": "write"}]
    assert limits["reach"] == "Acme (write) · 2 action groups"
    assert briefing["sources"] == []


def test_agent_context_has_no_limits_for_an_open_key() -> None:
    svc = asyncio.run(make_service())
    client = _client(*asyncio.run(_mint(svc, groups=None)))
    briefing = client.get("/api/v1/queries/agent-context").json()
    assert briefing["limits"] is None
    assert briefing["sources"] != []
