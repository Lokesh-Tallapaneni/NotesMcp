"""End-to-end coverage for the /api/v1/* API-key gate.

Builds a Veloce TestClient backed by a real UnifiedCache so the middleware,
the api_keys table, and the verify() round-trip are all exercised together.
"""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

_HEALTH_PATH = "/healthz"
_API_LIST_SOURCES = "/api/v1/sources"


def _client_with_aggregator() -> tuple[TestClient, object]:
    svc = asyncio.run(_build_aggregator())
    app = create_app(service=svc)
    return TestClient(app), svc


def test_loopback_client_bypasses_gate() -> None:
    """The default Veloce TestClient appears as 127.0.0.1; loopback is trusted."""
    client, _ = _client_with_aggregator()
    r = client.get(_API_LIST_SOURCES)
    # 200 means the gate let it through. The handler may return JSON.
    assert r.status_code == 200


def test_health_is_not_gated() -> None:
    """/healthz is outside /api/v1/* and stays open regardless of API key state."""
    client, _ = _client_with_aggregator()
    r = client.get(_HEALTH_PATH)
    assert r.status_code == 200


def test_authenticated_request_state_carries_prefix_through_to_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end via the real Veloce Request.state object — the prefix
    set by the middleware must be readable inside a route handler.

    Forces the gate's auth path by removing the TestClient host from the
    loopback bypass list. The four other middleware tests use a fake
    ``_FakeRequest`` to exercise the gate in isolation; this test pins
    the real ``Request.state`` interaction so a future Veloce upgrade
    that changes ``State`` semantics breaks here loudly.
    """
    from notesmcp.security import api_key_middleware as akmw

    monkeypatch.delenv("NOTESMCP_ALLOW_UNAUTHENTICATED_API", raising=False)
    # Force the gate to evaluate the auth path instead of short-circuiting
    # on loopback. In production a "testclient" host or a None client
    # never reaches the gate from outside the Python process; faking the
    # bypass off here mirrors what would happen if a real remote client
    # hit the gate over a socket.
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)

    svc = asyncio.run(_build_aggregator())
    minted = asyncio.run(ak.mint(svc.cache, label="end-to-end-test"))
    app = create_app(service=svc)

    captured: dict[str, str | None] = {}

    @app.get("/api/v1/_state_probe")  # type: ignore[no-untyped-def]
    async def _probe(request: object) -> dict[str, bool]:
        captured["prefix"] = getattr(getattr(request, "state", None), "api_key_prefix", None)
        return {"ok": True}

    client = TestClient(app)
    r = client.get(
        "/api/v1/_state_probe",
        headers={"Authorization": f"Bearer {minted.token}"},
    )
    assert r.status_code == 200
    assert captured["prefix"] == minted.prefix


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/mcp", "/mcp/some/sub", "/api/v1/sources"])
async def test_mcp_and_api_paths_are_both_gated(tmp_path, path: str) -> None:  # type: ignore[no-untyped-def]
    """The streamable-HTTP MCP endpoint is gated under the same posture as /api/v1/*."""
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.security.api_key_middleware import build_api_key_gate

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await ak.mint(cache, label="t")
        gate = build_api_key_gate(cache)

        class _FakeClient:
            host = "10.0.0.5"

        class _FakeURL:
            def __init__(self, p: str) -> None:
                self.path = p

        class _FakeRequest:
            client = _FakeClient()
            headers: dict[str, str] = {}  # noqa: RUF012
            state = type("S", (), {})()
            cookies: dict[str, str] = {}  # noqa: RUF012

            def __init__(self, p: str) -> None:
                self.url = _FakeURL(p)

        async def passthrough(_req: object) -> object:
            raise AssertionError("must not pass through")

        resp = await gate(_FakeRequest(path), passthrough)  # type: ignore[arg-type]
        assert resp.status_code == 401
    finally:
        await cache.close()


def test_unrelated_paths_are_not_gated_even_when_keys_exist() -> None:
    """Static, settings, dashboard, webhooks, health stay un-gated."""
    from notesmcp.security.api_key_middleware import is_gated_path

    for p in (
        "/today",
        "/dashboard",
        "/healthz",
        "/settings/security/api-keys",
        "/static/main.css",
        "/webhooks/github",
        "/mcpfake",  # not /mcp or /mcp/
        "/api",  # no trailing slash → not /api/v1/
    ):
        assert not is_gated_path(p), f"{p} should NOT be gated"
    for p in ("/api/v1/", "/api/v1/sources", "/mcp", "/mcp/", "/mcp/something"):
        assert is_gated_path(p), f"{p} SHOULD be gated"


@pytest.mark.asyncio
async def test_non_loopback_request_with_no_keys_blocks(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Drive the gate directly with a fake non-loopback request to assert
    the no-keys-and-not-loopback branch returns 401."""
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.security.api_key_middleware import build_api_key_gate

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        gate = build_api_key_gate(cache)

        class _FakeClient:
            host = "10.0.0.5"

        class _FakeURL:
            path = "/api/v1/sources"

        class _FakeRequest:
            client = _FakeClient()
            url = _FakeURL()
            headers: dict[str, str] = {}  # noqa: RUF012
            state = type("S", (), {})()
            cookies: dict[str, str] = {}  # noqa: RUF012

        async def passthrough(_req: object) -> object:
            raise AssertionError("call_next must not run; gate must block")

        resp = await gate(_FakeRequest(), passthrough)  # type: ignore[arg-type]
        assert resp.status_code == 401
        body = resp.body if isinstance(resp.body, bytes) else b""
        assert b"no_api_keys" in body
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_non_loopback_with_valid_token_allowed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Valid token + non-loopback client must pass through."""
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.security.api_key_middleware import build_api_key_gate

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        minted = await ak.mint(cache, label="t")
        gate = build_api_key_gate(cache)

        class _FakeClient:
            host = "10.0.0.5"

        class _FakeURL:
            path = "/api/v1/sources"

        class _FakeRequest:
            client = _FakeClient()
            url = _FakeURL()
            headers = {"authorization": f"Bearer {minted.token}"}  # noqa: RUF012
            state = type("S", (), {})()
            cookies: dict[str, str] = {}  # noqa: RUF012

        called = {"hit": False}

        async def passthrough(req: object) -> object:
            called["hit"] = True
            # Confirm the gate stashed the prefix on request.state for auditing.
            assert req.state.api_key_prefix == minted.prefix  # type: ignore[attr-defined]

            class _Resp:
                status_code = 200

            return _Resp()

        resp = await gate(_FakeRequest(), passthrough)  # type: ignore[arg-type]
        assert called["hit"]
        assert resp.status_code == 200
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_non_loopback_with_invalid_token_blocks(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.security.api_key_middleware import build_api_key_gate

    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        await ak.mint(cache, label="t")
        gate = build_api_key_gate(cache)

        class _FakeClient:
            host = "10.0.0.5"

        class _FakeURL:
            path = "/api/v1/sources"

        class _FakeRequest:
            client = _FakeClient()
            url = _FakeURL()
            headers = {"authorization": "Bearer nmcp_garbage.value"}  # noqa: RUF012
            state = type("S", (), {})()
            cookies: dict[str, str] = {}  # noqa: RUF012

        async def passthrough(_req: object) -> object:
            raise AssertionError("must not pass through")

        resp = await gate(_FakeRequest(), passthrough)  # type: ignore[arg-type]
        assert resp.status_code == 401
        body = resp.body if isinstance(resp.body, bytes) else b""
        assert b"invalid_api_key" in body
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_unauthenticated_api_env_disables_gate(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    """NOTESMCP_ALLOW_UNAUTHENTICATED_API=1 lets non-loopback through with no key."""
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.security.api_key_middleware import build_api_key_gate

    monkeypatch.setenv("NOTESMCP_ALLOW_UNAUTHENTICATED_API", "1")
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        gate = build_api_key_gate(cache)

        class _FakeClient:
            host = "10.0.0.5"

        class _FakeURL:
            path = "/api/v1/sources"

        class _FakeRequest:
            client = _FakeClient()
            url = _FakeURL()
            headers: dict[str, str] = {}  # noqa: RUF012
            state = type("S", (), {})()
            cookies: dict[str, str] = {}  # noqa: RUF012

        called = {"hit": False}

        async def passthrough(_req: object) -> object:
            from notesmcp.security.scope import current_actor

            called["hit"] = True
            actor = current_actor()
            called["scope"], called["kind"] = actor.scope, actor.kind  # type: ignore[union-attr]

            class _Resp:
                status_code = 200

            return _Resp()

        await gate(_FakeRequest(), passthrough)  # type: ignore[arg-type]
        assert called["hit"]
        # A reviewed agent, never admin: sync, sources and keys still need a real key.
        assert (called["scope"], called["kind"]) == ("write", "agent")
    finally:
        await cache.close()


def test_loopback_with_a_valid_token_runs_as_that_key() -> None:
    client, svc = _client_with_aggregator()
    token = asyncio.run(ak.mint(svc.cache, label="laptop", scope="read")).token  # type: ignore[attr-defined]
    r = client.get(_API_LIST_SOURCES, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


@pytest.mark.parametrize("token", ["nmcp_notakey.garbage", "not-even-a-key", "nmcp_"])
def test_loopback_with_an_invalid_token_is_rejected_not_waved_through(token: str) -> None:
    client, _ = _client_with_aggregator()
    r = client.get(_API_LIST_SOURCES, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_api_key"


def test_loopback_with_a_revoked_token_is_rejected() -> None:
    client, svc = _client_with_aggregator()
    minted = asyncio.run(ak.mint(svc.cache, label="old", scope="write"))  # type: ignore[attr-defined]
    asyncio.run(ak.revoke(svc.cache, prefix=minted.prefix))  # type: ignore[attr-defined]
    r = client.get(_API_LIST_SOURCES, headers={"Authorization": f"Bearer {minted.token}"})
    assert r.status_code == 401
