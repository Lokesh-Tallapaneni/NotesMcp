"""Keys, outbound webhooks, source credentials and sign-in codes live at their domain's path,
and the settings gate (a session or an admin key, and a CSRF token for a browser's writes)
follows them there.

On loopback the API-key gate lets every caller through, so for a browser this gate is what stops a
page on another site from minting a key or reading webhook secrets through the person's browser.
"""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.core.paths import API_PREFIX
from notesmcp.security.session import CSRF_HEADER

A = API_PREFIX
# (method, path) of every moved route; ids and names need not exist, the gate answers first.
MOVED = [
    ("GET", f"{A}/api-keys"),
    ("POST", f"{A}/api-keys"),
    ("PATCH", f"{A}/api-keys/nmk_x/fence"),
    ("DELETE", f"{A}/api-keys/nmk_x"),
    ("GET", f"{A}/api-keys/ai"),
    ("POST", f"{A}/api-keys/ai"),
    ("POST", f"{A}/api-keys/phone"),
    ("GET", f"{A}/webhooks/outbound"),
    ("POST", f"{A}/webhooks/outbound"),
    ("PATCH", f"{A}/webhooks/outbound/w1"),
    ("DELETE", f"{A}/webhooks/outbound/w1"),
    ("POST", f"{A}/webhooks/outbound/w1/secret"),
    ("POST", f"{A}/webhooks/outbound/w1/test"),
    ("GET", f"{A}/webhooks/outbound/w1/attempts"),
    ("PUT", f"{A}/sources/github/credentials"),
    ("DELETE", f"{A}/sources/github/credentials"),
    ("POST", f"{A}/settings/sign-in-codes"),
    ("PUT", f"{A}/settings/sign-in-codes"),
    ("DELETE", f"{A}/settings/sign-in-codes"),
]
WRITES = [(m, p) for m, p in MOVED if m != "GET"]
GONE = [
    ("GET", f"{A}/settings/api-keys"),
    ("POST", f"{A}/settings/connect-ai"),
    ("POST", f"{A}/settings/connect-phone"),
    ("GET", f"{A}/settings/webhooks"),
    ("POST", f"{A}/settings/sources/github"),
    ("POST", f"{A}/settings/sign-in-codes/setup"),
    ("POST", f"{A}/settings/sign-in-codes/confirm"),
    ("POST", f"{A}/settings/sign-in-codes/off"),
]


@pytest.mark.parametrize(("method", "path"), MOVED)
def test_a_signed_out_caller_is_asked_to_sign_in(
    client: TestClient, method: str, path: str
) -> None:
    r = client.request(method, path, json={}, follow_redirects=False)
    assert r.status_code == 401, (path, r.status_code, r.text[:200])
    assert r.json()["code"] == "session_required"


@pytest.mark.parametrize(("method", "path"), WRITES)
def test_a_browser_write_without_its_csrf_token_is_refused(
    authed_client: TestClient, method: str, path: str
) -> None:
    token = authed_client._base_headers.pop(CSRF_HEADER)
    try:
        r = authed_client.request(method, path, json={}, follow_redirects=False)
    finally:
        authed_client._base_headers[CSRF_HEADER] = token
    assert r.status_code == 403, (path, r.status_code, r.text[:200])
    assert r.json()["code"] == "csrf_failed"


@pytest.mark.parametrize(("method", "path"), GONE)
def test_the_old_settings_paths_are_gone(authed_client: TestClient, method: str, path: str) -> None:
    r = authed_client.request(method, path, json={}, follow_redirects=False)
    assert r.status_code in (404, 405), (path, r.status_code)
