"""A fenced key's caller: its fence worked out per call, and the project and action checks."""

from __future__ import annotations

import pytest

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, NotFoundError
from notesmcp.core.fence import Fence
from notesmcp.mcp_surface import stdio_identity
from notesmcp.security import api_keys as ak
from notesmcp.security.api_key_middleware import build_api_key_gate
from notesmcp.security.scope import (
    ActionNotAllowedError,
    Actor,
    ScopeError,
    acting_as,
    current_actor,
    require_action,
    require_project,
)
from notesmcp.web.app import create_app
from tests._sign_in_kinds import KINDS, SignInKind, key_of, sign_in_token
from tests.mcp_server._helpers import make_service

_FENCE = Fence(roots=(("a", "read"),), read=frozenset({"a", "a1"}), write=frozenset())


def _agent(**kw: object) -> Actor:
    return Actor(prefix="k", label="k", scope="write", **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", KINDS)
async def test_fence_includes_subprojects_created_later(kind: SignInKind) -> None:
    svc = await make_service()
    acme = await svc.create_project("Acme")
    token = await sign_in_token(svc.cache, kind, projects=[(acme.id, "write")])
    key = await key_of(svc.cache, token)
    web = await svc.create_project("Web", acme.id)
    actor = await ak.key_actor(svc.cache, key)
    assert actor.fence is not None
    assert actor.fence.read == {acme.id, web.id}
    assert actor.fence.write == {acme.id, web.id}


async def test_read_root_gives_no_write() -> None:
    svc = await make_service()
    acme = await svc.create_project("Acme")
    home = await svc.create_project("Home")
    fence = await ak.expand_fence(svc.cache, [(acme.id, "write"), (home.id, "read")])
    assert fence.read == {acme.id, home.id}
    assert fence.write == {acme.id}
    assert fence.single_write_root == acme.id


def test_require_project_outside_is_not_found_with_the_missing_message() -> None:
    with acting_as(_agent(fence=_FENCE)), pytest.raises(NotFoundError) as err:
        require_project("b", "read", missing="item not found: x")
    assert str(err.value) == "item not found: x"


def test_require_project_inside_passes_and_no_project_is_outside() -> None:
    with acting_as(_agent(fence=_FENCE)):
        require_project("a1", "read", missing="m")
        with pytest.raises(NotFoundError):
            require_project(None, "read", missing="m")


def test_require_project_read_only_refuses_write_as_scope() -> None:
    # The key can see the project, so it is told what it lacks rather than that it is missing.
    with acting_as(_agent(fence=_FENCE)), pytest.raises(ScopeError) as err:
        require_project("a", "write", missing="m")
    assert err.value.details() == {"needed": "write", "actual": "read"}


def test_require_project_passes_without_fence_or_actor() -> None:
    require_project("anything", "write", missing="m")
    with acting_as(_agent()):
        require_project("anything", "write", missing="m")


def test_require_action_refuses_unlisted() -> None:
    with acting_as(_agent(actions=frozenset({"find_items"}))):
        require_action("find_items")
        with pytest.raises(ActionNotAllowedError) as err:
            require_action("delete_item")
    assert err.value.details() == {"action": "delete_item"}
    assert err.value.status == 403


def test_require_action_passes_without_list() -> None:
    with acting_as(_agent()):
        require_action("delete_item")


async def test_gate_gives_a_fenced_key_its_fence(tmp_path: object) -> None:
    svc = await make_service()
    acme = await svc.create_project("Acme")
    minted = await ak.mint(
        svc.cache, label="bot", projects=[(acme.id, "read")], scope="read", actions=["find_items"]
    )
    gate = build_api_key_gate(svc.cache)
    seen: dict[str, Actor | None] = {}

    class _Request:
        client = type("C", (), {"host": "10.0.0.5"})()
        url = type("U", (), {"path": "/api/v1/items"})()
        headers = {"authorization": f"Bearer {minted.token}"}  # noqa: RUF012
        state = type("S", (), {})()
        cookies: dict[str, str] = {}  # noqa: RUF012
        method = "GET"

    async def passthrough(_req: object) -> object:
        seen["actor"] = current_actor()
        return type("R", (), {"status_code": 200})()

    await gate(_Request(), passthrough)  # type: ignore[arg-type]
    actor = seen["actor"]
    assert actor is not None and actor.fence is not None
    assert actor.fence.read == {acme.id}
    assert actor.actions == {"find_items"}


async def test_stdio_without_key_refused_when_require_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    svc = await make_service()
    with pytest.raises(ConfigError, match="set NOTESMCP_API_KEY"):
        await stdio_identity(create_app(service=svc), svc.cache, Settings(api_key=None))


async def test_stdio_with_fenced_key_carries_fence() -> None:
    svc = await make_service()
    acme = await svc.create_project("Acme")
    minted = await ak.mint(svc.cache, label="bot", projects=[(acme.id, "write")])
    with await stdio_identity(create_app(service=svc), svc.cache, Settings(api_key=minted.token)):
        actor = current_actor()
    assert actor is not None and actor.fence is not None
    assert actor.fence.write == {acme.id}
