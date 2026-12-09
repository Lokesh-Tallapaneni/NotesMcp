"""A key's action list hides tools on MCP and refuses the same actions over REST."""

from __future__ import annotations

from collections.abc import Iterable

import pytest
from veloce import TestClient
from veloce.contrib.mcp.server import MCPServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.mcp_surface import mcp_mount_options
from notesmcp.security import api_keys as ak
from notesmcp.security.actions import all_action_names, expand_groups
from notesmcp.security.scope import acting_as
from notesmcp.web.app import create_app
from tests.mcp_server._helpers import McpToolError, list_tool_names, make_service, mcp_call
from tests.mcp_server.test_stdio_identity import _initialized

H = {"Content-Type": "application/json"}


async def _keyed(
    svc: AggregatorService, *, groups: Iterable[str] | None, fenced_to: str | None = None
) -> tuple[MCPServer, TestClient, ak.APIKey]:
    app = create_app(service=svc)
    minted = await ak.mint(
        svc.cache,
        label="bot",
        projects=[(fenced_to, "write")] if fenced_to else (),
        actions=None if groups is None else expand_groups(groups),
        known_actions=all_action_names(app),
    )
    key = await ak.verify(svc.cache, token=minted.token)
    assert key is not None
    server = MCPServer(app, tool_filter=mcp_mount_options(Settings())["tool_filter"])
    client = TestClient(app)
    client._base_headers["Authorization"] = f"Bearer {minted.token}"
    return await _initialized(server), client, key


async def test_hidden_tool_absent_from_list() -> None:
    svc = await make_service()
    server, _client, key = await _keyed(svc, groups=[])
    with acting_as(await ak.key_actor(svc.cache, key)):
        names = await list_tool_names(server)
    assert "find_items" in names
    assert "create_item" not in names
    assert "send_message" not in names


async def test_hidden_tool_refused_on_call() -> None:
    svc = await make_service()
    server, _client, key = await _keyed(svc, groups=[])
    with acting_as(await ak.key_actor(svc.cache, key)), pytest.raises(McpToolError):
        await mcp_call(server, "create_item", title="sneaky")
    assert await svc.cache.count_item_rows() == 0


async def test_same_action_refused_over_rest() -> None:
    svc = await make_service()
    item = await svc.add_item(title="t", is_task=True)
    _server, client, _key = await _keyed(svc, groups=["edit_items"])
    created = client.post("/api/v1/items", json={"title": "fine"}, headers=H)
    assert created.status_code == 201, created.text
    done = client.patch(f"/api/v1/items/{item.id}", json={"done": True}, headers=H)
    assert (done.status_code, done.json()["code"]) == (403, "action_not_allowed")
    assert done.json()["details"] == {"action": "complete_item"}


async def test_complete_only_key_completes_but_cannot_retitle() -> None:
    svc = await make_service()
    item = await svc.add_item(title="t", is_task=True)
    _server, client, _key = await _keyed(svc, groups=["complete"])
    both = client.patch(f"/api/v1/items/{item.id}", json={"done": True, "title": "x"}, headers=H)
    assert both.status_code == 403
    done = client.patch(f"/api/v1/items/{item.id}", json={"done": True}, headers=H)
    assert done.status_code == 200, done.text


async def test_ui_read_models_allowed_with_read_group() -> None:
    svc = await make_service()
    _server, client, _key = await _keyed(svc, groups=[])
    assert client.get("/api/ui/today/view").status_code == 200
    assert client.get("/api/v1/queries/today").status_code == 200


async def test_server_wide_route_looks_missing_to_fenced_key() -> None:
    svc = await make_service()
    acme = await svc.create_project("Acme")
    server, client, key = await _keyed(svc, groups=None, fenced_to=str(acme.id))
    r = client.get("/api/v1/sources")
    assert (r.status_code, r.json()["code"]) == (404, "not_found")
    with acting_as(await ak.key_actor(svc.cache, key)):
        names = await list_tool_names(server)
    assert "list_sources" not in names
    assert "find_items" in names


async def test_key_without_action_list_sees_todays_set() -> None:
    svc = await make_service()
    plain, _client, key = await _keyed(svc, groups=None)
    with acting_as(await ak.key_actor(svc.cache, key)):
        keyed = await list_tool_names(plain)
    unfiltered = await list_tool_names(await _initialized(MCPServer(create_app(service=svc))))
    assert keyed == unfiltered
