"""Reproductions for production-deployment-plan P4 (scoped keys) and P5 (who changed it)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.credentials.store import CredentialStore
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import Actor, ScopeError, acting_as
from tests.databases import make_cache

HEADERS = {"X-Requested-With": "NotesMCP"}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_REQUIRE_AUTH", raising=False)


@pytest.fixture
async def svc():
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    service = AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    yield service
    await cache.close()


def _mint(client: TestClient, label: str, **kw: object) -> str:
    return asyncio.run(ak.mint(client.app.state.service.cache, label=label, **kw)).token  # type: ignore[arg-type]


def _bearer(token: str) -> dict[str, str]:
    return {**HEADERS, "Authorization": f"Bearer {token}"}


# ----------------------------------------------------------------------------- P4


async def test_p4_keys_carry_scope_expiry_and_last_used(svc: AggregatorService) -> None:
    soon = datetime.now(UTC) + timedelta(days=30)
    minted = await ak.mint(svc.cache, label="phone", scope="read", expires_at=soon)
    await ak.verify(svc.cache, token=minted.token)
    (key,) = await ak.list_keys(svc.cache)
    assert (key.label, key.scope) == ("phone", "read")
    assert key.expires_at is not None and key.last_used_at is not None


async def test_p4_unknown_scope_is_rejected(svc: AggregatorService) -> None:
    with pytest.raises(ValidationError, match="scope"):
        await ak.mint(svc.cache, label="x", scope="root")


async def test_p4_expired_keys_do_not_authenticate(svc: AggregatorService) -> None:
    ak.clear_verify_cache()
    minted = await ak.mint(
        svc.cache, label="old", scope="write", expires_at=datetime.now(UTC) + timedelta(days=1)
    )
    assert await ak.verify(svc.cache, token=minted.token) is not None
    ak.clear_verify_cache()
    async with svc.cache.connect() as conn:
        past = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        await conn.execute("UPDATE api_keys SET expires_at = ?", (past,))
    assert await ak.verify(svc.cache, token=minted.token) is None


async def test_p4_keys_minted_before_scopes_existed_keep_full_access(
    svc: AggregatorService,
) -> None:
    async with svc.cache.connect() as conn:
        await conn.execute(
            "INSERT INTO api_keys (prefix, secret_sha256, label, created_at, scope) "
            "VALUES ('legacy01', ?, 'legacy', '2026-01-01', 'admin')",
            (b"\x00",),
        )
    (key,) = await ak.list_keys(svc.cache)
    assert key.scope == "admin"


async def test_p4_read_scope_cannot_write_but_can_read(svc: AggregatorService) -> None:
    item = await svc.add_item(title="seen")
    with acting_as(Actor(prefix="r", label="reader", scope="read")):
        assert (await svc.get_item(item.id)).item.title == "seen"
        assert len(await svc.find_items()) == 1
        for attempt in (
            svc.add_item(title="nope"),
            svc.update_item(item.id, title="nope"),
            svc.archive_item(item.id),
            svc.set_parent(item.id, None),
        ):
            with pytest.raises(ScopeError):
                await attempt


async def test_p4_write_scope_cannot_run_admin_operations(svc: AggregatorService) -> None:
    with acting_as(Actor(prefix="w", label="writer", scope="write")):
        await svc.add_item(title="fine")
        with pytest.raises(ScopeError):
            await svc.rebuild_source("local")


async def test_p4_internal_calls_without_an_actor_are_trusted(svc: AggregatorService) -> None:
    item = await svc.add_item(title="background job")
    (change,) = await svc.cache.list_changes(item_id=str(item.id))
    assert (change["actor_label"], change["by_agent"]) == ("system", 0)


def test_p4_read_key_over_http_gets_403_on_writes_and_200_on_reads(client: TestClient) -> None:
    token = _mint(client, "reader", scope="read")
    ok = client.get("/api/v1/queries/find-items", headers=_bearer(token))
    assert ok.status_code == 200, ok.text
    denied = client.post("/api/v1/items", json={"title": "x"}, headers=_bearer(token))
    assert denied.status_code == 403
    assert denied.json()["code"] == "insufficient_scope"


@pytest.mark.parametrize("scope", ["read", "write"])
def test_only_an_admin_key_can_list_the_connected_keys(client: TestClient, scope: str) -> None:
    token = _mint(client, f"{scope}er", scope=scope)
    denied = client.get("/api/v1/api-keys/connected", headers=_bearer(token))
    assert denied.status_code == 403
    assert denied.json()["code"] == "insufficient_scope"
    admin = _mint(client, "owner", scope="admin")
    assert client.get("/api/v1/api-keys/connected", headers=_bearer(admin)).status_code == 200


def test_p4_write_key_can_write_but_not_trigger_admin_sync(client: TestClient) -> None:
    token = _mint(client, "writer", scope="write")
    assert (
        client.post("/api/v1/items", json={"title": "x"}, headers=_bearer(token)).status_code == 201
    )
    r = client.post("/api/v1/sources/sync", json={"source": "local"}, headers=_bearer(token))
    assert r.status_code == 403


def test_p4_expired_key_over_http_is_401(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ak.clear_verify_cache()
    token = _mint(client, "gone", scope="write", expires_at=datetime.now(UTC) + timedelta(days=1))

    async def expire() -> None:
        async with client.app.state.service.cache.connect() as conn:
            past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
            await conn.execute("UPDATE api_keys SET expires_at = ?", (past,))

    asyncio.run(expire())
    ak.clear_verify_cache()
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    r = client.get("/api/v1/sources", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


# ----------------------------------------------------------------------------- P5


def test_p5_every_change_records_which_key_made_it(client: TestClient) -> None:
    laptop = _mint(client, "claude-laptop", scope="write")
    desktop = _mint(client, "codex-desktop", scope="write")
    created = client.post("/api/v1/items", json={"title": "shared"}, headers=_bearer(laptop)).json()
    iid = created["id"]
    client.patch(f"/api/v1/items/{iid}", json={"body": "edited"}, headers=_bearer(desktop))
    detail = client.get(f"/api/v1/items/{iid}", headers=_bearer(laptop)).json()
    assert detail["last_changed"]["actor"] == "codex-desktop"
    assert detail["last_changed"]["op"] == "update_item"
    view = client.get(f"/api/ui/items/{iid}/view").json()
    assert view["last_changed"]["actor"] == "codex-desktop"


def test_p5_history_lists_every_change_newest_first(client: TestClient) -> None:
    laptop = _mint(client, "claude-laptop", scope="write")
    desktop = _mint(client, "codex-desktop", scope="write")
    iid = client.post(
        "/api/v1/items", json={"title": "t", "is_task": True}, headers=_bearer(laptop)
    ).json()["id"]
    client.patch(f"/api/v1/items/{iid}", json={"title": "t2"}, headers=_bearer(desktop))
    client.patch(f"/api/v1/items/{iid}", json={"done": True}, headers=_bearer(laptop))
    changes = asyncio.run(client.app.state.service.cache.list_changes(item_id=iid))
    assert [c["actor_label"] for c in changes] == [
        "claude-laptop",
        "codex-desktop",
        "claude-laptop",
    ]
    assert [c["op"] for c in changes] == ["mark_done", "update_item", "add_item"]
    assert all(c["request_id"] for c in changes)


def test_p5_activity_page_names_the_actor(client: TestClient) -> None:
    token = _mint(client, "claude-laptop", scope="write")
    client.post("/api/v1/items", json={"title": "from the laptop"}, headers=_bearer(token))
    events = client.get("/api/v1/changes").json()["items"]
    mine = [e for e in events if e["item_title"] == "from the laptop"]
    assert mine and mine[0]["actor"] == "claude-laptop"


def test_p5_browser_and_loopback_edits_are_attributed_too(client: TestClient) -> None:
    iid = client.post("/api/v1/items", json={"title": "local"}, headers=HEADERS).json()["id"]
    detail = client.get(f"/api/v1/items/{iid}").json()
    assert detail["last_changed"]["actor"] == "local"


async def test_p5_reads_and_internal_calls_are_not_logged_as_user_changes(
    svc: AggregatorService,
) -> None:
    item = await svc.add_item(title="quiet")
    await svc.get_item(item.id)
    changes = await svc.cache.list_changes(item_id=str(item.id))
    assert [c["op"] for c in changes] == ["add_item"]
    assert changes[0]["actor_label"] == "system"


# ----------------------------------------------------------------------------- MCP over HTTP


def _mcp_call(client: TestClient, token: str, tool: str, arguments: dict) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    r = client.post("/mcp", json=body, headers=headers)
    assert r.status_code == 200, r.text
    text = r.text
    if text.startswith("event:") or "\ndata:" in text:
        text = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")][-1]
    import json

    return json.loads(text)


def test_scopes_and_attribution_hold_over_mcp_http(client: TestClient) -> None:
    client.app.mount_mcp(transport="http", path="/mcp")
    reader = _mint(client, "mcp-reader", scope="read")
    writer = _mint(client, "mcp-writer", scope="write")

    denied = _mcp_call(client, reader, "create_item", {"title": "from a read key"})
    flat = str(denied)
    assert "insufficient_scope" in flat or "scope" in flat.lower(), flat
    assert asyncio.run(client.app.state.service.find_items()) == []

    made = _mcp_call(client, writer, "create_item", {"title": "from a write key"})
    assert "error" not in made or not made["error"], made
    (item,) = asyncio.run(client.app.state.service.find_items())
    changes = asyncio.run(client.app.state.service.cache.list_changes(item_id=str(item.id)))
    assert changes[0]["actor_label"] == "mcp-writer"


def test_p12_agents_page_lists_connected_keys_with_their_last_activity(client: TestClient) -> None:
    writer = _mint(client, "claude-laptop", scope="write")
    _mint(client, "idle-phone", scope="read")
    client.post("/api/v1/items", json={"title": "shared note"}, headers=_bearer(writer))
    assert client.get("/agents").status_code == 200
    keys = {k["label"]: k for k in client.get("/api/v1/api-keys/connected").json()["items"]}
    assert keys["claude-laptop"]["scope"] == "write"
    assert keys["claude-laptop"]["last_change"]["op"] == "add_item"
    assert keys["idle-phone"]["scope"] == "read" and keys["idle-phone"]["last_used_at"] is None
    assert keys["idle-phone"]["last_change"] is None
