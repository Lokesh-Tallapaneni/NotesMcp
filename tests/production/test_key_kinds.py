"""Key kinds: an agent key is reviewed and held by agent rules, a person key acts like you."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.cache.unified import _MIGRATIONS_DIR, UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.security import api_keys as ak
from tests.databases import SQLITE_UPGRADE, make_cache
from tests.web.conftest import client  # noqa: F401

HEADERS = {"X-Requested-With": "NotesMCP"}


def _key(client: TestClient, kind: str, scope: str = "write", label: str = "") -> dict[str, str]:  # noqa: F811
    cache = client.app.state.service.cache
    minted = asyncio.run(ak.mint(cache, label=label or f"{kind}-{scope}", scope=scope, kind=kind))
    return {**HEADERS, "Authorization": f"Bearer {minted.token}"}


def _changes(client: TestClient) -> list[dict]:  # noqa: F811
    return client.get("/api/v1/inbox/changes").json()["items"]


def _set_rule(client: TestClient, rule: str, enabled: bool) -> None:  # noqa: F811
    r = client.post(
        "/api/v1/agents/rules", json={"rule": rule, "enabled": enabled}, headers=HEADERS
    )
    assert r.status_code == 200


def _create_edit_archive(client: TestClient, headers: dict[str, str]) -> str:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "Plan", "is_task": True}, headers=headers)
    assert made.status_code == 201
    item = str(made.json()["id"])
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": "Plan B"}, headers=headers).status_code
        == 200
    )
    assert (
        client.patch(f"/api/v1/items/{item}", json={"archived": True}, headers=headers).status_code
        == 200
    )
    return item


def test_person_key_changes_are_not_queued_and_show_as_you(client: TestClient) -> None:  # noqa: F811
    item = _create_edit_archive(client, _key(client, "person", label="my-phone"))
    assert _changes(client) == []
    assert client.get("/api/ui/nav/counts").json()["review"] == 0
    events = [
        e for e in client.get("/api/v1/activity/feed").json()["items"] if e["item_id"] == item
    ]
    assert {e["op"] for e in events} == {"add_item", "update_item", "archive_item"}
    assert all(e["is_agent"] is False and e["revertable"] is False for e in events)
    assert {e["actor"] for e in events} == {"my-phone"}


def test_agent_key_changes_are_still_queued_and_show_as_ai(client: TestClient) -> None:  # noqa: F811
    item = _create_edit_archive(client, _key(client, "agent", label="claude-laptop"))
    assert len(_changes(client)) == 3
    assert client.get("/api/ui/nav/counts").json()["review"] == 3
    events = [
        e for e in client.get("/api/v1/activity/feed").json()["items"] if e["item_id"] == item
    ]
    assert len(events) == 3 and all(e["is_agent"] is True for e in events)


def test_hold_rules_hold_agent_keys_but_not_person_keys(client: TestClient) -> None:  # noqa: F811
    _set_rule(client, "hold_deletes", True)
    _set_rule(client, "agents_create_notes", False)
    person, agent = _key(client, "person"), _key(client, "agent")
    for headers, held in ((person, False), (agent, True)):
        note = client.post("/api/v1/items", json={"title": "note"}, headers=headers)
        task = client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=HEADERS)
        archive = client.patch(
            f"/api/v1/items/{task.json()['id']}", json={"archived": True}, headers=headers
        )
        if held:
            assert note.status_code == 403 and note.json()["code"] == "held_by_rule"
            assert (
                archive.status_code == 403 and archive.json()["details"]["rule"] == "hold_deletes"
            )
        else:
            assert note.status_code == 201 and archive.status_code == 200


def test_a_person_key_can_review_agent_changes_one_by_one_and_all_at_once(
    client: TestClient,  # noqa: F811
) -> None:
    agent, person = _key(client, "agent"), _key(client, "person")
    for n in range(3):
        client.post("/api/v1/items", json={"title": f"n{n}"}, headers=agent)
    first, *_ = _changes(client)
    r = client.post(f"/api/v1/inbox/changes/{first['id']}/accept", json={}, headers=person)
    assert r.status_code == 200
    r = client.post("/api/v1/inbox/changes/accept-all", json={}, headers=person)
    assert r.json() == {"accepted": 2} and _changes(client) == []


def test_a_read_only_person_key_still_cannot_write_or_review(client: TestClient) -> None:  # noqa: F811
    reader = _key(client, "person", scope="read")
    r = client.post("/api/v1/items", json={"title": "x"}, headers=reader)
    assert r.status_code == 403 and r.json()["code"] == "insufficient_scope"
    r = client.post("/api/v1/inbox/changes/accept-all", json={}, headers=reader)
    assert r.status_code == 403 and r.json()["code"] == "insufficient_scope"


@pytest.mark.parametrize(
    ("kind", "scope"),
    [("agent", "read"), ("agent", "write"), ("person", "write"), ("person", "admin")],
)
def test_whoami_reports_the_keys_scope_and_kind(
    client: TestClient,  # noqa: F811
    kind: str,
    scope: str,
) -> None:
    me = client.get("/api/v1/agents/whoami", headers=_key(client, kind, scope=scope)).json()
    assert (me["scope"], me["kind"]) == (scope, kind)
    assert me["registered"] is False and len(me["prefix"]) == 8


def test_whoami_on_the_dashboard_is_you_with_full_access(client: TestClient) -> None:  # noqa: F811
    me = client.get("/api/v1/agents/whoami").json()
    assert (me["scope"], me["kind"]) == ("admin", "person")


def test_connected_keys_list_each_keys_kind(client: TestClient) -> None:  # noqa: F811
    _key(client, "person", label="my-phone")
    _key(client, "agent", label="claude-laptop")
    keys = client.get("/api/v1/agents/connected-keys").json()["items"]
    assert {k["label"]: k["kind"] for k in keys} == {"my-phone": "person", "claude-laptop": "agent"}


async def test_mint_rejects_an_unknown_kind(tmp_path: Path) -> None:
    cache = make_cache(str(tmp_path / "k.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(ValidationError, match="must be agent or person"):
            await ak.mint(cache, label="x", kind="robot")
        assert await ak.list_keys(cache) == []
    finally:
        await cache.close()


def test_mint_key_cli_rejects_an_unknown_kind() -> None:
    from notesmcp.entrypoint import main

    with pytest.raises(SystemExit) as exit_info:
        main(["--mint-key", "x", "--kind", "robot"])
    assert exit_info.value.code == 2


class _SchemaTwentyOne(UnifiedCache):
    """The cache as it was before migration 0022 (key kinds)."""

    _MIGRATIONS_DIR = None  # set per test


@SQLITE_UPGRADE
async def test_upgrading_marks_old_keys_as_agents_and_old_changes_by_the_old_rule(
    tmp_path: Path,
) -> None:
    old_dir = tmp_path / "old_migrations"
    old_dir.mkdir()
    for sql in sorted(_MIGRATIONS_DIR.glob("*.sql")):
        if int(sql.stem.split("_", 1)[0]) <= 21:
            shutil.copy(sql, old_dir / sql.name)
    _SchemaTwentyOne._MIGRATIONS_DIR = old_dir  # type: ignore[assignment]
    db = tmp_path / "notes.db"
    old = _SchemaTwentyOne(path=str(db))
    await old.open()
    await old.migrate()
    conn = old._require_conn()
    await conn.execute(
        "INSERT INTO api_keys (prefix, secret_sha256, label, created_at, scope) "
        "VALUES ('oldkey01', x'00', 'claude', '2026-01-01', 'write')"
    )
    for actor in ("local", "system", "oldkey01", "anonymous"):
        await conn.execute(
            "INSERT INTO item_changes (item_id, op, actor_prefix, actor_label, at, diff) "
            "VALUES ('i1', 'update_item', ?, ?, '2026-01-01', '{\"title\": [\"a\", \"b\"]}')",
            (actor, actor),
        )
    assert (await old.list_schema_versions())[-1] == 21
    await old.close()

    upgraded = make_cache(str(db))
    await upgraded.open()
    try:
        await upgraded.migrate()
        (key,) = await ak.list_keys(upgraded)
        assert (key.label, key.kind) == ("claude", "agent")
        queued = {r["actor_prefix"] for r in await upgraded.list_unreviewed_changes()}
        assert queued == {"oldkey01", "anonymous"}
        assert await upgraded.count_unreviewed_changes() == 2
    finally:
        await upgraded.close()


def test_a_read_key_cannot_send_an_edit_even_when_it_names_no_field(client: TestClient) -> None:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=HEADERS)
    item = str(made.json()["id"])
    viewer = _key(client, "person", scope="read", label="viewer")
    assert client.patch(f"/api/v1/items/{item}", json={}, headers=viewer).status_code == 403
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": "x"}, headers=viewer).status_code
        == 403
    )


def test_a_write_key_can_still_send_an_edit(client: TestClient) -> None:  # noqa: F811
    made = client.post("/api/v1/items", json={"title": "t", "is_task": True}, headers=HEADERS)
    item = str(made.json()["id"])
    editor = _key(client, "person", scope="write", label="editor")
    assert client.patch(f"/api/v1/items/{item}", json={}, headers=editor).status_code == 200
    assert (
        client.patch(f"/api/v1/items/{item}", json={"title": "x"}, headers=editor).status_code
        == 200
    )
