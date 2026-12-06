"""A browser signed in with the master key may use the dashboard's API calls on a keyed server."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.security import api_key_middleware as akmw
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

PASSPHRASE = "test-passphrase-for-dashboard-session"
H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1/nav/counts"


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A server in remote mode: keys needed everywhere, caller not on the same machine."""
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    svc = asyncio.run(_build_aggregator())
    asyncio.run(ak.mint(svc.cache, label="existing", scope="write"))
    yield TestClient(create_app(service=svc))


def _sign_in(client: TestClient, passphrase: str = PASSPHRASE) -> int:
    r = client.post(
        "/settings/login", data={"passphrase": passphrase, "next": "/"}, follow_redirects=False
    )
    return r.status_code


def test_a_signed_out_browser_is_refused(remote: TestClient) -> None:
    r = remote.get(API, headers=H)
    assert r.status_code == 401
    assert r.json()["code"] == "missing_api_key"


def test_signing_in_with_the_master_key_unlocks_the_dashboard_calls(remote: TestClient) -> None:
    assert _sign_in(remote) == 303
    assert remote.get(API, headers=H).status_code == 200


def test_a_wrong_master_key_unlocks_nothing(remote: TestClient) -> None:
    assert _sign_in(remote, "not-the-key") != 303
    assert remote.get(API, headers=H).status_code == 401


def test_a_signed_in_browser_can_make_changes_with_the_same_origin_marker(
    remote: TestClient,
) -> None:
    _sign_in(remote)
    r = remote.post("/api/v1/items", json={"title": "from the dashboard"}, headers=H)
    assert r.status_code == 201


def test_a_cross_site_form_post_with_the_cookie_is_refused(remote: TestClient) -> None:
    _sign_in(remote)
    r = remote.post(
        "/api/v1/items",
        content="title=evil",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 403
    assert r.json()["code"] == "csrf_blocked"


def test_a_tampered_cookie_is_refused(remote: TestClient) -> None:
    r = remote.get(API, headers={**H, "Cookie": "notesmcp_session=tampered.value"})
    assert r.status_code == 401


def test_the_session_does_not_open_the_mcp_endpoint(remote: TestClient) -> None:
    _sign_in(remote)
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    r = remote.post("/mcp", json=body, headers={"Accept": "application/json, text/event-stream"})
    assert r.status_code == 401


def test_a_bad_api_key_is_not_rescued_by_the_cookie(remote: TestClient) -> None:
    _sign_in(remote)
    r = remote.get(API, headers={**H, "Authorization": "Bearer nmcp_bad00000.notarealsecret"})
    assert r.status_code == 401


def test_a_real_api_key_still_works_without_a_cookie(remote: TestClient) -> None:
    key = asyncio.run(ak.mint(remote.app.state.service.cache, label="phone", scope="write"))
    r = remote.get(API, headers={**H, "Authorization": f"Bearer {key.token}"})
    assert r.status_code == 200


def test_signing_out_locks_the_dashboard_again(remote: TestClient) -> None:
    _sign_in(remote)
    remote.post("/settings/logout", follow_redirects=False)
    remote.cookies.clear()
    assert remote.get(API, headers=H).status_code == 401


# --- what the browser fetches on its own (img src, download links, EventSource) ------------------
# These carry only the cookie: no key header and no same-origin marker.

PIXEL_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/"
    "PchI7wAAAABJRU5ErkJggg=="
)


def _attachment(remote: TestClient) -> str:
    item = remote.post("/api/v1/items", json={"title": "with a picture"}, headers=H).json()
    att = remote.post(
        f"/api/v1/items/{item['id']}/attachments",
        json={"file_name": "dot.png", "content_base64": PIXEL_B64},
        headers=H,
    )
    assert att.status_code == 201, att.text
    return str(att.json()["id"])


def test_an_attachment_opens_with_the_cookie_alone_and_is_not_cached(remote: TestClient) -> None:
    _sign_in(remote)
    r = remote.get(f"/api/v1/attachments/{_attachment(remote)}/file")
    assert r.status_code == 200
    assert "no-store" in r.headers["cache-control"]
    assert "max-age" not in r.headers["cache-control"]


def test_an_attachment_is_refused_after_signing_out(remote: TestClient) -> None:
    _sign_in(remote)
    att = _attachment(remote)
    remote.post("/settings/logout", follow_redirects=False)
    remote.cookies.clear()
    assert remote.get(f"/api/v1/attachments/{att}/file").status_code == 401


def test_the_export_link_downloads_with_the_cookie_alone(remote: TestClient) -> None:
    _sign_in(remote)
    r = remote.get("/api/v1/export")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    remote.cookies.clear()
    assert remote.get("/api/v1/export").status_code == 401


def test_the_event_stream_admits_the_cookie_alone(
    remote: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.web.api import events

    # A full subscriber table answers at once, so the gate decision is visible without streaming.
    monkeypatch.setattr(events, "MAX_SSE_SUBSCRIBERS", 0)
    assert remote.get("/api/v1/events").status_code == 401
    _sign_in(remote)
    r = remote.get("/api/v1/events")
    assert r.status_code == 503 and r.json()["code"] == "too_many_subscribers"
