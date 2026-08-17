"""End-to-end coverage for /settings/security/master-key.

The rotation handler must:
* require a valid session cookie (else redirect to /settings/login)
* validate the current key against app.state.master_key
* enforce new_key == confirm and non-empty
* re-encrypt every stored credential and persist the new key to disk
* invalidate the session cookie so the user lands on /settings/login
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
    from notesmcp.security.session import COOKIE_NAME, CSRF_HEADER, csrf_token

    cookie = client.cookies.get(COOKIE_NAME)
    client._base_headers[CSRF_HEADER] = csrf_token(cookie, master_key=mk.value)
    return client, mk


def test_master_key_get_requires_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client, _ = _client_with_master(monkeypatch, tmp_path)
    r = client.get("/settings/security/master-key", follow_redirects=False)
    assert r.status_code == 303
    assert "/settings/login" in r.headers["location"]


def test_master_key_get_renders_with_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, _ = _authed_client(monkeypatch, tmp_path)
    r = client.get("/settings/security/master-key")
    assert r.status_code == 200
    assert "Master key" in r.text
    # Auto-generated banner-style pill text from the template
    assert "auto-generated" in r.text


def test_master_key_post_rejects_wrong_current(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, _ = _authed_client(monkeypatch, tmp_path)
    r = client.post(
        "/settings/security/master-key",
        data={"current": "WRONG", "new_key": "newpass-12345", "confirm": "newpass-12345"},
        follow_redirects=False,
    )
    assert r.status_code == 401
    assert "did not match" in r.text


def test_master_key_post_rejects_mismatched_confirm(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, mk = _authed_client(monkeypatch, tmp_path)
    r = client.post(
        "/settings/security/master-key",
        data={"current": mk.value, "new_key": "newpass-12345", "confirm": "different"},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert "does not match" in r.text


def test_master_key_post_rejects_identical_new_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, mk = _authed_client(monkeypatch, tmp_path)
    r = client.post(
        "/settings/security/master-key",
        data={"current": mk.value, "new_key": mk.value, "confirm": mk.value},
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert "identical" in r.text


def test_master_key_post_success_rotates_and_redirects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client, mk = _authed_client(monkeypatch, tmp_path)
    new = "fresh-rotated-secret-xyz"
    r = client.post(
        "/settings/security/master-key",
        data={"current": mk.value, "new_key": new, "confirm": new},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/settings/login?next=/settings/security"
    # The session cookie was deleted (rotation invalidates all sessions)
    set_cookie = r.headers.get("set-cookie", "")
    assert COOKIE_NAME in set_cookie
    # The new key was persisted to disk
    key_file = tmp_path / "_cfg" / "master.key"
    assert key_file.read_text(encoding="utf-8").strip() == new
