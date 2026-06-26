"""Open-redirect guard on /settings/login (?next= / form next)."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from notesmcp.web.routes.settings import _safe_next_path
from tests.web.conftest import _TEST_PASSPHRASE, _build_aggregator


@pytest.mark.parametrize(
    "raw,expected",
    [
        # Allowed: ordinary in-app paths.
        ("/settings", "/settings"),
        ("/settings/security/api-keys", "/settings/security/api-keys"),
        ("/dashboard", "/dashboard"),
        # Rejected: full schemes hijack the destination.
        ("https://evil.com/x", "/settings"),
        ("http://evil.com", "/settings"),
        ("javascript:alert(1)", "/settings"),
        # Rejected: protocol-relative URLs route off-site too.
        ("//evil.com/x", "/settings"),
        ("/\\evil.com", "/settings"),
        # Rejected: response-splitting / null injection.
        ("/foo\r\nLocation: http://evil.com", "/settings"),
        ("/foo\nbar", "/settings"),
        ("/\x00", "/settings"),
        # Rejected: Unicode line separators that some JS contexts treat like \n.
        ("/foo\u2028bar", "/settings"),
        ("/foo\u2029bar", "/settings"),
        # Rejected: anything that does not start with a single slash.
        ("settings", "/settings"),
        ("", "/settings"),
        # Rejected: non-string (e.g. multipart upload that arrived as bytes).
        (None, "/settings"),
        (123, "/settings"),
    ],
)
def test_safe_next_path_constrains_targets(raw: object, expected: str) -> None:
    assert _safe_next_path(raw) == expected


def test_login_post_with_offsite_next_does_not_redirect_offsite(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End-to-end: a successful login with next=https://evil.com lands on /settings."""
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    r = client.post(
        "/settings/login",
        data={"passphrase": _TEST_PASSPHRASE, "next": "https://evil.com/x"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/settings"


def test_login_get_with_offsite_next_renders_safe_form_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /settings/login?next=javascript:... must put a safe path in the form."""
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc))
    r = client.get("/settings/login?next=javascript:alert(1)")
    assert r.status_code == 200
    # The unsafe target must not have been written back into the form.
    assert "javascript:" not in r.text
    assert 'value="/settings"' in r.text
