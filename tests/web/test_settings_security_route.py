"""/settings/security — IP + origin allowlists + toggles."""

from __future__ import annotations


def test_get_renders(authed_client):  # type: ignore[no-untyped-def]
    r = authed_client.get("/settings/security")
    assert r.status_code == 200
    assert "Allowed origins" in r.text
    assert "Allowed IPs" in r.text


def test_unauthed_redirects(client):  # type: ignore[no-untyped-def]
    r = client.get("/settings/security", follow_redirects=False)
    assert r.status_code == 303
    assert "/settings/login" in r.headers["location"]


def test_post_persists(authed_client, monkeypatch):  # type: ignore[no-untyped-def]
    # Disable gating during this test so the round-trip GET isn't blocked by the
    # very allowlists we're saving (testserver IP isn't in 192.168.1.0/24).
    monkeypatch.setenv("NOTESMCP_DISABLE_GATING", "1")
    r = authed_client.post(
        "/settings/security",
        data={
            "allowed_origins": "http://a\nhttp://b",
            "allowed_ips": "192.168.1.0/24",
            "require_master_key_for_dashboard": "on",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    r2 = authed_client.get("/settings/security")
    assert "http://a" in r2.text
    assert "192.168.1.0/24" in r2.text
    assert "checked" in r2.text


def test_post_blank_clears(authed_client):  # type: ignore[no-untyped-def]
    authed_client.post(
        "/settings/security",
        data={"allowed_ips": "10.0.0.0/8"},
        follow_redirects=False,
    )
    authed_client.post(
        "/settings/security",
        data={"allowed_origins": "", "allowed_ips": ""},
        follow_redirects=False,
    )
    r = authed_client.get("/settings/security")
    assert "10.0.0.0/8" not in r.text


# --- N-011 regression: CSRF enforcement on settings POSTs ------------------


def test_settings_post_without_csrf_token_is_rejected(authed_client) -> None:
    """A valid session but no CSRF token must 403 (forged cross-site POST)."""
    from notesmcp.security.session import CSRF_HEADER

    saved = authed_client._base_headers.pop(CSRF_HEADER, None)
    try:
        r = authed_client.post(
            "/settings/security",
            data={"require_master_key_for_dashboard": "on"},
            follow_redirects=False,
        )
        assert r.status_code == 403
        assert "csrf" in r.text.lower()
    finally:
        if saved is not None:
            authed_client._base_headers[CSRF_HEADER] = saved


def test_settings_post_with_wrong_csrf_token_is_rejected(authed_client) -> None:
    from notesmcp.security.session import CSRF_HEADER

    authed_client._base_headers[CSRF_HEADER] = "forged-token"
    r = authed_client.post(
        "/settings/security",
        data={"require_master_key_for_dashboard": "on"},
        follow_redirects=False,
    )
    assert r.status_code == 403
