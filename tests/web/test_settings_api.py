"""JSON settings API: access control, API keys, master key and source credentials."""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.providers.contract import HealthCheck
from tests.databases import ON_POSTGRES

_MARK = {"X-Requested-With": "NotesMCP"}


def test_security_round_trip_and_validation(authed_client: TestClient) -> None:
    body = {
        "allowed_origins": ["https://notes.example.com", " "],
        "allowed_ips": [],
        "require_master_key_for_dashboard": True,
        "trust_proxy_headers": False,
    }
    saved = authed_client.put("/api/v1/settings/security", json=body)
    assert saved.status_code == 200
    assert saved.json()["allowed_origins"] == ["https://notes.example.com"]
    assert saved.json()["allowed_ips"] == []
    assert authed_client.get("/api/v1/settings/security").json()["require_master_key_for_dashboard"]


def test_security_rejects_a_malformed_ip(authed_client: TestClient) -> None:
    body = {
        "allowed_origins": [],
        "allowed_ips": ["not-an-ip"],
        "require_master_key_for_dashboard": False,
        "trust_proxy_headers": False,
    }
    r = authed_client.put("/api/v1/settings/security", json=body)
    assert r.status_code == 422 and "not an IP" in r.text


def test_api_key_mint_list_revoke_cycle(authed_client: TestClient) -> None:
    minted = authed_client.post(
        "/api/v1/settings/api-keys", json={"label": "laptop", "scope": "read", "expires_days": 7}
    ).json()
    assert minted["token"].startswith("nmcp_")
    keys = authed_client.get("/api/v1/settings/api-keys").json()["items"]
    assert [(k["label"], k["scope"], k["revoked_at"]) for k in keys] == [("laptop", "read", None)]
    assert "token" not in keys[0]
    assert (
        authed_client.delete(
            f"/api/v1/settings/api-keys/{minted['prefix']}", headers=_MARK
        ).status_code
        == 204
    )
    assert authed_client.get("/api/v1/settings/api-keys").json()["items"][0]["revoked_at"]


@pytest.mark.parametrize(
    "body",
    [
        {"label": "  "},
        {"label": "x", "scope": "root"},
        {"label": "x", "expires_days": 0},
        {"label": "x", "kind": "robot"},
        {"label": "x", "kind": ""},
    ],
)
def test_api_key_mint_rejects_bad_input(authed_client: TestClient, body: dict) -> None:
    assert authed_client.post("/api/v1/settings/api-keys", json=body).status_code == 422


@pytest.mark.parametrize("kind", ["agent", "person"])
def test_api_key_mint_records_the_kind(authed_client: TestClient, kind: str) -> None:
    minted = authed_client.post("/api/v1/settings/api-keys", json={"label": "k", "kind": kind})
    assert minted.status_code == 201 and minted.json()["kind"] == kind
    (key,) = authed_client.get("/api/v1/settings/api-keys").json()["items"]
    assert key["kind"] == kind


def test_api_key_kind_defaults_to_agent(authed_client: TestClient) -> None:
    authed_client.post("/api/v1/settings/api-keys", json={"label": "k"})
    (key,) = authed_client.get("/api/v1/settings/api-keys").json()["items"]
    assert key["kind"] == "agent"


def test_the_json_key_form_mints_a_person_key_and_lists_its_kind(authed_client: TestClient) -> None:
    r = authed_client.post(
        "/api/v1/settings/api-keys", json={"label": "my-phone", "scope": "write", "kind": "person"}
    )
    assert r.status_code == 201
    (key,) = authed_client.get("/api/v1/settings/api-keys").json()["items"]
    assert (key["label"], key["kind"]) == ("my-phone", "person")


def test_the_json_key_form_rejects_an_unknown_kind(authed_client: TestClient) -> None:
    r = authed_client.post("/api/v1/settings/api-keys", json={"label": "x", "kind": "robot"})
    assert r.status_code in (400, 422)
    assert authed_client.get("/api/v1/settings/api-keys").json()["items"] == []


def test_the_old_settings_pages_send_you_to_the_settings_shell(authed_client: TestClient) -> None:
    targets = {
        "/settings/security": "/settings?tab=signin",
        "/settings/security/api-keys": "/settings?tab=keys",
        "/settings/security/master-key": "/settings?tab=master",
    }
    for old, new in targets.items():
        r = authed_client.get(old, follow_redirects=False)
        assert (r.status_code, r.headers["location"]) == (303, new), old


def test_the_old_settings_forms_no_longer_exist(authed_client: TestClient) -> None:
    for path in (
        "/settings/security",
        "/settings/security/api-keys",
        "/settings/security/master-key",
        "/settings/github",
        "/settings/local",
    ):
        assert authed_client.post(
            path, data={"label": "x"}, follow_redirects=False
        ).status_code in (404, 405)


def test_revoking_an_unknown_key_is_404(authed_client: TestClient) -> None:
    assert authed_client.delete("/api/v1/settings/api-keys/nope", headers=_MARK).status_code == 404


def test_master_key_rotation_checks_the_current_key(authed_client_unlocked: TestClient) -> None:
    bad = authed_client_unlocked.post(
        "/api/v1/settings/master-key", json={"current": "wrong", "new_key": "n", "confirm": "n"}
    )
    assert bad.status_code == 422 and "did not match" in bad.text
    info = authed_client_unlocked.get("/api/v1/settings/master-key").json()
    assert "source" in info


def test_master_key_rotation_requires_matching_confirmation(
    authed_client_unlocked: TestClient,
) -> None:
    from tests.web.conftest import _TEST_PASSPHRASE

    r = authed_client_unlocked.post(
        "/api/v1/settings/master-key",
        json={"current": _TEST_PASSPHRASE, "new_key": "new-key-1", "confirm": "different"},
    )
    assert r.status_code == 422 and "confirmation" in r.text


def test_source_save_refuses_unknown_and_locked(
    authed_client: TestClient, authed_client_unlocked: TestClient
) -> None:
    assert (
        authed_client.post("/api/v1/settings/sources/local", json={"values": {}}).status_code >= 400
    )
    assert (
        authed_client_unlocked.post(
            "/api/v1/settings/sources/nope", json={"values": {}}
        ).status_code
        == 404
    )


def test_source_save_runs_the_provider_check(
    authed_client_unlocked: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unhealthy(name: str, creds: dict, *, cache: object, settings: object) -> HealthCheck:
        return HealthCheck(healthy=False, latency_ms=3, exc_class="AuthError")

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", unhealthy)
    r = authed_client_unlocked.post("/api/v1/settings/sources/local", json={"values": {}})
    assert r.status_code == 422 and "AuthError" in r.text


def test_security_refuses_an_allowlist_that_would_lock_the_caller_out(
    authed_client: TestClient,
) -> None:
    body = {
        "allowed_origins": [],
        "allowed_ips": ["10.0.0.0/8"],
        "require_master_key_for_dashboard": False,
        "trust_proxy_headers": False,
    }
    r = authed_client.put("/api/v1/settings/security", json=body)
    assert r.status_code == 422 and "lock you out" in r.text
    assert authed_client.get("/api/v1/settings/security").json()["allowed_ips"] == []


def test_connect_wizard_page_needs_a_session_and_carries_the_csrf_meta(
    client: TestClient, authed_client: TestClient
) -> None:
    gated = client.get("/settings/connect", follow_redirects=False)
    assert gated.status_code == 303 and "/settings/login" in gated.headers["location"]
    page = authed_client.get("/settings/connect")
    assert page.status_code == 200
    assert 'name="csrf" content="' in page.text and "Connect a source" in page.text


def test_mcp_settings_report_the_toolset_and_ready_to_paste_configs(
    authed_client: TestClient,
) -> None:
    data = authed_client.get("/api/v1/settings/mcp").json()
    assert data["toolset"] in {"full", "core", "search"} and data["core_tools"] > 0
    http = data["http_config"]["mcpServers"]["notesmcp"]
    assert http["type"] == "http" and http["url"].endswith("/mcp")
    assert "<your key>" in http["headers"]["Authorization"]
    assert data["stdio_config"]["mcpServers"]["notesmcp"]["command"] == "uv"


def test_mcp_settings_need_a_session(client: TestClient) -> None:
    gated = client.get("/api/v1/settings/mcp", follow_redirects=False)
    assert gated.status_code in {303, 401, 403}


def _healthy_and_counted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def healthy(name: str, creds: dict, *, cache: object, settings: object) -> HealthCheck:
        calls.append(name)
        return HealthCheck(healthy=True, latency_ms=3, exc_class=None)

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", healthy)
    return calls


def _bearer(client: TestClient, scope: str) -> dict[str, str]:
    import asyncio

    from notesmcp.security import api_keys as ak

    cache = client.app.state.service.cache
    minted = asyncio.run(ak.mint(cache, label=f"{scope}-key", scope=scope, kind="person"))
    return {"Authorization": f"Bearer {minted.token}"}


def test_saving_a_source_with_a_key_below_admin_is_refused_before_anything_is_tried(
    authed_client_unlocked: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _healthy_and_counted(monkeypatch)
    headers = _bearer(authed_client_unlocked, "write")
    r = authed_client_unlocked.post(
        "/api/v1/settings/sources/local", json={"values": {}}, headers=headers
    )
    assert r.status_code == 403 and r.json()["code"] == "insufficient_scope"
    assert calls == [], "the provider must not be called for a key that may not save"


def test_saving_a_source_with_an_admin_key_still_works(
    authed_client_unlocked: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _healthy_and_counted(monkeypatch)
    headers = _bearer(authed_client_unlocked, "admin")
    r = authed_client_unlocked.post(
        "/api/v1/settings/sources/local", json={"values": {}}, headers=headers
    )
    assert r.status_code == 200 and calls == ["local"]


# --- the settings API answers API clients in JSON, and admin keys may use it --------------------


def test_the_settings_api_answers_a_signed_out_caller_with_json_401(client: TestClient) -> None:
    r = client.get("/api/v1/settings/security", follow_redirects=False)
    assert r.status_code == 401
    assert r.json()["code"] == "session_required"


def test_the_settings_pages_still_send_a_signed_out_browser_to_sign_in(client: TestClient) -> None:
    r = client.get("/settings/security", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/settings/login")


def test_an_admin_key_may_use_the_settings_api_without_a_session(client: TestClient) -> None:
    headers = _bearer(client, "admin")
    r = client.get("/api/v1/settings/security", headers=headers, follow_redirects=False)
    assert r.status_code == 200
    minted = client.post(
        "/api/v1/settings/api-keys",
        json={"label": "phone", "scope": "read"},
        headers=headers,
        follow_redirects=False,
    )
    assert minted.status_code == 201 and minted.json()["token"].startswith("nmcp_")


@pytest.mark.parametrize("scope", ["read", "write"])
def test_a_key_below_admin_is_refused_the_settings_api_in_json(
    client: TestClient, scope: str
) -> None:
    r = client.get(
        "/api/v1/settings/api-keys", headers=_bearer(client, scope), follow_redirects=False
    )
    assert r.status_code == 403
    assert r.json()["code"] == "insufficient_scope"


def test_an_admin_key_may_revoke_a_key_without_a_session(client: TestClient) -> None:
    import asyncio

    from notesmcp.security import api_keys as ak

    victim = asyncio.run(ak.mint(client.app.state.service.cache, label="old", scope="read"))
    r = client.delete(
        f"/api/v1/settings/api-keys/{victim.prefix}",
        headers=_bearer(client, "admin"),
        follow_redirects=False,
    )
    assert r.status_code == 204
    listed = client.get("/api/v1/settings/api-keys", headers=_bearer(client, "admin")).json()
    (row,) = [k for k in listed["items"] if k["prefix"] == victim.prefix]
    assert row["revoked_at"]


@pytest.mark.parametrize("scope", ["read", "write"])
def test_a_key_below_admin_may_not_mint_or_revoke(client: TestClient, scope: str) -> None:
    import asyncio

    from notesmcp.security import api_keys as ak

    other = asyncio.run(ak.mint(client.app.state.service.cache, label="other", scope="read"))
    headers = _bearer(client, scope)
    minted = client.post("/api/v1/settings/api-keys", json={"label": "x"}, headers=headers)
    revoked = client.delete(f"/api/v1/settings/api-keys/{other.prefix}", headers=headers)
    assert minted.status_code == revoked.status_code == 403


def test_the_database_in_use_is_named_for_settings(authed_client: TestClient) -> None:
    r = authed_client.get("/api/v1/settings/database")
    assert r.status_code == 200
    assert r.json()["database"].startswith("postgres (host " if ON_POSTGRES else "sqlite (")
