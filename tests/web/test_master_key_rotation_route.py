"""End-to-end coverage for the master key rotation API (``/api/v1/settings/master-key``).

The rotation handler must:
* require a valid session cookie (else 401)
* validate the current key against app.state.master_key
* enforce new_key == confirm and non-empty
* re-encrypt every stored credential and persist the new key to disk
* tell the Settings page to sign in again (the old key no longer verifies)
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.credentials.master_key import MasterKey
from notesmcp.security.session import COOKIE_NAME
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _client_with_master(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, value: str = "the-current-key"
) -> tuple[TestClient, MasterKey]:
    # Steer the on-disk key file into tmp_path so the suite never writes to ~/.config.
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    # Aggregator built with master_key so the credential store is unlocked; the
    # rotation handler requires an unlocked store to re-encrypt anything.
    svc = asyncio.run(_build_aggregator(master_key=value))
    mk = MasterKey(value=value, source="auto", path=tmp_path / "_cfg" / "master.key")
    app = create_app(service=svc, master_key=mk)
    return TestClient(app), mk


def _authed_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[TestClient, MasterKey]:
    client, mk = _client_with_master(monkeypatch, tmp_path)
    # Authenticate via the canonical login round-trip so the TestClient picks
    # up the signed-cookie via its own cookie jar.
    r = client.post(
        "/settings/login",
        data={"passphrase": mk.value, "next": "/settings"},
        follow_redirects=False,
    )
    assert r.status_code == 303, f"login setup failed: {r.status_code} {r.text}"
    from notesmcp.security.session import CSRF_HEADER, csrf_token

    cookie = client.cookies.get(COOKIE_NAME)
    client._base_headers[CSRF_HEADER] = csrf_token(cookie, master_key=mk.value)
    return client, mk


def test_master_key_api_requires_a_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, _ = _client_with_master(monkeypatch, tmp_path)
    r = client.get("/api/v1/settings/master-key", follow_redirects=False)
    assert r.status_code == 401


def test_master_key_rotation_rejects_wrong_current(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, _ = _authed_client(monkeypatch, tmp_path)
    r = client.post(
        "/api/v1/settings/master-key",
        json={"current": "WRONG", "new_key": "newpass-12345", "confirm": "newpass-12345"},
    )
    assert r.status_code == 422 and "did not match" in r.text


def test_master_key_rotation_rejects_mismatched_confirm(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, mk = _authed_client(monkeypatch, tmp_path)
    r = client.post(
        "/api/v1/settings/master-key",
        json={"current": mk.value, "new_key": "newpass-12345", "confirm": "different"},
    )
    assert r.status_code == 422 and "confirmation" in r.text


def test_master_key_rotation_rejects_an_identical_new_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, mk = _authed_client(monkeypatch, tmp_path)
    r = client.post(
        "/api/v1/settings/master-key",
        json={"current": mk.value, "new_key": mk.value, "confirm": mk.value},
    )
    assert r.status_code == 422


def test_master_key_rotation_success_persists_the_key_and_asks_to_sign_in_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, mk = _authed_client(monkeypatch, tmp_path)
    new = "fresh-rotated-secret-xyz"
    r = client.post(
        "/api/v1/settings/master-key",
        json={"current": mk.value, "new_key": new, "confirm": new},
    )
    assert r.status_code == 200 and r.json() == {"ok": True, "relogin": True}
    key_file = tmp_path / "_cfg" / "master.key"
    assert key_file.read_text(encoding="utf-8").strip() == new
