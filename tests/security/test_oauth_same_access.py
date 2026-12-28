"""An OAuth app and an API key with the same limits may do exactly the same over /mcp."""

from __future__ import annotations

from collections.abc import AsyncIterator, Collection
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.mcp_surface import http_mcp_options
from notesmcp.security import api_keys as ak
from notesmcp.security.actions import expand_groups
from notesmcp.web.app import create_app
from tests._sign_in_kinds import KINDS, SignInKind, key_of, sign_in_token
from tests.oauth_helpers import PUBLIC_URL
from tests.security.test_mcp_identity import _call_tool, _open_session, _rpc_body
from tests.web.conftest import _build_aggregator

Live = tuple[LiveServer, AggregatorService]


@pytest.fixture
async def live() -> AsyncIterator[Live]:
    svc = await _build_aggregator()
    cfg = Settings(public_url=PUBLIC_URL, require_auth=True)
    app = create_app(service=svc, settings=cfg)
    app.mount_mcp(transport="http", path="/mcp", **http_mcp_options(cfg, app.state.mcp_sessions))
    async with LiveServer(app) as server:
        yield server, svc


async def _session(live: Live, kind: SignInKind, **limits: Any) -> tuple[dict[str, str], str]:
    server, svc = live
    token = await sign_in_token(svc.cache, kind, **limits)
    return await _open_session(server, {"Authorization": f"Bearer {token}"}), token


async def _tools(server: LiveServer, session: dict[str, str]) -> set[str]:
    names: set[str] = set()
    cursor: str | None = None
    while True:
        params = {"cursor": cursor} if cursor else {}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": params}
        result = _rpc_body((await server.post("/mcp", json=body, headers=session)).text)["result"]
        names |= {t["name"] for t in result["tools"]}
        cursor = result.get("nextCursor")
        if not cursor:
            return names


async def _refusal(server: LiveServer, session: dict[str, str], name: str, **args: Any) -> str:
    """What a refused call answers, to compare between the two kinds."""
    params = {"name": name, "arguments": args}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    reply = _rpc_body((await server.post("/mcp", json=body, headers=session)).text)
    reply.pop("id", None)
    assert "error" in reply or reply["result"].get("isError"), reply
    return str(reply)


@pytest.mark.parametrize(
    ("scope", "groups", "fenced"),
    [
        ("write", None, False),
        ("read", None, False),
        ("write", ["comments"], False),
        ("write", None, True),
    ],
    ids=["open", "read", "one-group", "fenced"],
)
async def test_same_tool_list(
    live: Live, scope: str, groups: Collection[str] | None, fenced: bool
) -> None:
    server, svc = live
    acme = await svc.create_project("Acme")
    limits = {
        "scope": scope,
        "actions": None if groups is None else expand_groups(groups),
        "projects": [(acme.id, "write")] if fenced else [],
    }
    seen = [await _tools(server, (await _session(live, kind, **limits))[0]) for kind in KINDS]
    assert seen[0] == seen[1]
    assert "find_items" in seen[0]
    assert ("list_sources" in seen[0]) is (groups is None and not fenced)
    assert ("create_item" in seen[0]) is (groups is None)


async def test_same_refusals(live: Live) -> None:
    server, svc = live
    acme, bravo = await svc.create_project("Acme"), await svc.create_project("Bravo")
    inside = await svc.add_item(title="in", project_id=acme.id)
    outside = await svc.add_item(title="out", project_id=bravo.id)
    answers = []
    for kind in KINDS:
        hidden, _ = await _session(live, kind, actions=expand_groups([]))
        reader, _ = await _session(live, kind, scope="read")
        fenced, _ = await _session(live, kind, projects=[(acme.id, "write")])
        looker, _ = await _session(live, kind, projects=[(acme.id, "read")])
        answers.append(
            [
                await _refusal(server, hidden, "create_item", title="x"),
                await _refusal(server, reader, "create_item", title="x"),
                await _refusal(server, fenced, "get_item", item_id=outside.id),
                await _refusal(server, looker, "update_item", item_id=inside.id, title="x"),
            ]
        )
    assert answers[0] == answers[1]


@pytest.mark.parametrize("kind", KINDS)
async def test_changes_wait_in_review(live: Live, kind: SignInKind) -> None:
    server, svc = live
    session, _ = await _session(live, kind)
    owner = await ak.mint(svc.cache, label="phone", scope="admin", kind="person")
    made = await _call_tool(server, session, "create_item", title="From the app")
    (change,) = (
        await server.get(
            "/api/v1/changes?review=pending", headers={"Authorization": f"Bearer {owner.token}"}
        )
    ).json()["items"]
    assert (change["actor"], change["op"], change["item_id"]) == (
        "Claude",
        "add_item",
        made["id"],
    )


@pytest.mark.parametrize("kind", KINDS)
async def test_narrowing_applies_to_the_next_call(live: Live, kind: SignInKind) -> None:
    from notesmcp.services import api_keys as key_service

    server, svc = live
    acme, bravo = await svc.create_project("Acme"), await svc.create_project("Bravo")
    item = await svc.add_item(title="out", project_id=bravo.id)
    session, token = await _session(live, kind)
    await _call_tool(server, session, "get_item", item_id=item.id)
    prefix = (await key_of(svc.cache, token)).prefix
    await key_service.set_limits(svc, prefix, projects=[(acme.id, "write")], action_groups=None)
    assert "not" in await _refusal(server, session, "get_item", item_id=item.id)
