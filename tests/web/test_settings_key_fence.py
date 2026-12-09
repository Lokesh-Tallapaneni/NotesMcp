# ruff: noqa: F811
"""Settings mints and edits keys limited to some projects and action groups."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.services.api_keys import FENCE_NOTICE, fence_notice
from tests.web.conftest import authed_client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1/settings/api-keys"


def _project(client: TestClient, name: str, parent: str | None = None) -> str:
    r = client.post("/api/v1/projects", json={"name": name, "parent_id": parent}, headers=H)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def _row(client: TestClient, prefix: str) -> dict[str, Any]:
    rows = client.get(P, headers=H).json()["items"]
    return next(r for r in rows if r["prefix"] == prefix)


def _as(token: str) -> dict[str, str]:
    return {**H, "Authorization": f"Bearer {token}"}


def test_mint_route_with_projects_and_groups(authed_client: TestClient) -> None:
    client = authed_client
    acme = _project(client, "Acme")
    web = _project(client, "Web", acme)
    r = client.post(
        P,
        json={
            "label": "bot",
            "projects": [{"project_id": web, "access": "write"}],
            "action_groups": ["comments"],
        },
        headers=H,
    )
    assert r.status_code == 201, r.text
    row = _row(client, r.json()["prefix"])
    assert row["projects"] == [{"project_id": web, "path": "Acme › Web", "access": "write"}]  # noqa: RUF001
    states = {g["key"]: g["state"] for g in row["action_groups"]}
    assert states["read"] == "all" and states["comments"] == "all"
    assert states["edit_items"] == "none"


def test_plain_key_lists_no_limits(authed_client: TestClient) -> None:
    client = authed_client
    prefix = client.post(P, json={"label": "plain"}, headers=H).json()["prefix"]
    row = _row(client, prefix)
    assert (row["projects"], row["action_groups"]) == ([], None)


def test_unknown_group_is_refused_by_name(authed_client: TestClient) -> None:
    client = authed_client
    r = client.post(P, json={"label": "bot", "action_groups": ["everything"]}, headers=H)
    assert r.status_code == 422
    assert r.json()["details"]["field"] == "action_groups"


def test_patch_fence_person_only(authed_client: TestClient) -> None:
    client = authed_client
    acme = _project(client, "Acme")
    target = client.post(P, json={"label": "bot"}, headers=H).json()["prefix"]
    admin = asyncio.run(
        ak.mint(client.app.state.service.cache, label="agent-admin", scope="admin", kind="agent")
    ).token
    r = client.patch(
        f"{P}/{target}/fence",
        json={"projects": [{"project_id": acme, "access": "read"}]},
        headers=_as(admin),
    )
    assert (r.status_code, r.json()["code"]) == (403, "person_key_required")
    assert _row(client, target)["projects"] == []


def test_patch_fence_takes_effect_next_request(authed_client: TestClient) -> None:
    client = authed_client
    acme = _project(client, "Acme")
    other = _project(client, "Other")
    theirs = client.post(
        "/api/v1/items", json={"title": "theirs", "project_id": other}, headers=H
    ).json()["id"]
    minted = client.post(P, json={"label": "bot"}, headers=H).json()
    assert client.get(f"/api/v1/items/{theirs}", headers=_as(minted["token"])).status_code == 200
    r = client.patch(
        f"{P}/{minted['prefix']}/fence",
        json={"projects": [{"project_id": acme, "access": "write"}], "action_groups": None},
        headers=H,
    )
    assert r.status_code == 200, r.text
    assert r.json()["projects"][0]["path"] == "Acme"
    assert client.get(f"/api/v1/items/{theirs}", headers=_as(minted["token"])).status_code == 404


def test_fence_notice_shown_when_fenced_and_loopback_trusted(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = authed_client
    monkeypatch.delenv("NOTESMCP_REQUIRE_AUTH", raising=False)
    assert client.get(P, headers=H).json()["fence_notice"] is None
    acme = _project(client, "Acme")
    client.post(
        P, json={"label": "bot", "projects": [{"project_id": acme, "access": "read"}]}, headers=H
    )
    assert client.get(P, headers=H).json()["fence_notice"] == FENCE_NOTICE


def test_fence_notice_gone_when_local_calls_need_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    fenced = ak.APIKey(
        prefix="p",
        label="bot",
        scope="write",
        created_at="2026-12-01T00:00:00+00:00",
        last_used_at=None,
        revoked_at=None,
        projects=(("acme", "read"),),
    )
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    assert fence_notice([fenced]) is None
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "0")
    assert fence_notice([fenced]) == FENCE_NOTICE


def test_reach_line_on_settings_and_agents(authed_client: TestClient) -> None:
    client = authed_client
    acme = _project(client, "Acme")
    prefix = client.post(
        P,
        json={
            "label": "bot",
            "projects": [{"project_id": acme, "access": "write"}],
            "action_groups": ["comments"],
        },
        headers=H,
    ).json()["prefix"]
    assert _row(client, prefix)["reach"] == "Acme (write) · 2 action groups"
    agents = client.get("/api/v1/agents/connected-keys", headers=H).json()["items"]
    assert (
        next(k for k in agents if k["prefix"] == prefix)["reach"]
        == "Acme (write) · 2 action groups"
    )
    choices = [g["key"] for g in client.get(P, headers=H).json()["group_choices"]]
    assert choices[0] == "read" and "comments" in choices
