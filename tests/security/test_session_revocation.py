"""Session cookies can be revoked: signing out moves the session epoch every cookie is signed in."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.security import api_key_middleware as akmw
from notesmcp.security import api_keys as ak
from notesmcp.security.session import COOKIE_NAME, csrf_token, issue, verify
from notesmcp.security.settings_store import AppSettings, AppSettingsStore
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

PASSPHRASE = "test-passphrase-for-session-revocation"
H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1/nav/counts"


def test_a_cookie_from_an_older_epoch_is_refused() -> None:
    old = issue(master_key=PASSPHRASE, epoch=0)
    assert verify(old, master_key=PASSPHRASE, epoch=0)
    assert not verify(old, master_key=PASSPHRASE, epoch=1)


def test_a_cookie_from_the_current_epoch_is_accepted_and_not_in_a_later_one() -> None:
    cookie = issue(master_key=PASSPHRASE, epoch=3)
    assert verify(cookie, master_key=PASSPHRASE, epoch=3)
    assert not verify(cookie, master_key=PASSPHRASE, epoch=4)
    assert not verify(cookie, master_key=PASSPHRASE, epoch=0)


async def test_the_epoch_survives_saving_access_settings() -> None:
    svc = await _build_aggregator()
    store = AppSettingsStore(cache=svc.cache)
    assert (await store.snapshot()).session_epoch == 0
    assert await store.bump_session_epoch() == 1
    await store.save(AppSettings(allowed_ips=("10.0.0.0/8",)))
    assert await store.bump_session_epoch() == 2
    snap = await store.snapshot()
    assert snap.session_epoch == 2 and snap.allowed_ips == ("10.0.0.0/8",)


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    monkeypatch.setenv("NOTESMCP_REQUIRE_AUTH", "1")
    monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    svc = asyncio.run(_build_aggregator())
    asyncio.run(ak.mint(svc.cache, label="existing", scope="write"))
    yield TestClient(create_app(service=svc))


def _sign_in(client: TestClient) -> str:
    r = client.post(
        "/settings/login", data={"passphrase": PASSPHRASE, "next": "/"}, follow_redirects=False
    )
    assert r.status_code == 303
    cookie = client.cookies.get(COOKIE_NAME)
    assert cookie
    return str(cookie)


def _with_cookie(cookie: str) -> dict[str, str]:
    return {**H, "Cookie": f"{COOKIE_NAME}={cookie}"}


def test_s01_sign_out_ends_this_browser_only(remote: TestClient) -> None:
    laptop = _sign_in(remote)
    remote.cookies.clear()
    phone = _sign_in(remote)
    r = remote.post("/settings/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings/login?signed_out=1"
    set_cookie = r.headers.get("set-cookie", "")
    assert COOKIE_NAME in set_cookie and "nm_signed_in" in set_cookie  # both are cleared here
    remote.cookies.clear()
    # The other browser (and even a copy of this cookie) keeps working: only "everywhere" revokes.
    assert remote.get(API, headers=_with_cookie(laptop)).status_code == 200
    assert remote.get(API, headers=_with_cookie(phone)).status_code == 200


def test_a_stranger_posting_sign_out_does_not_sign_the_owner_out(remote: TestClient) -> None:
    owner = _sign_in(remote)
    remote.cookies.clear()
    remote.post("/settings/logout", follow_redirects=False)
    assert remote.get(API, headers=_with_cookie(owner)).status_code == 200


def test_sign_out_everywhere_revokes_every_browser(remote: TestClient) -> None:
    laptop = _sign_in(remote)
    remote.cookies.clear()
    phone = _sign_in(remote)
    remote.cookies.clear()
    r = remote.post(
        "/api/v1/settings/sessions/revoke",
        json={},
        headers={
            **_with_cookie(phone),
            "x-csrf-token": csrf_token(phone, master_key=PASSPHRASE),
        },
    )
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert remote.get(API, headers=_with_cookie(laptop)).status_code == 401
    assert remote.get(API, headers=_with_cookie(phone)).status_code == 401
    # Signing in again afterwards works.
    assert remote.get(API, headers=_with_cookie(_sign_in(remote))).status_code == 200


def test_sign_out_everywhere_needs_a_session_or_an_admin_key(remote: TestClient) -> None:
    owner = _sign_in(remote)
    remote.cookies.clear()
    r = remote.post("/api/v1/settings/sessions/revoke", json={}, headers=H)
    assert r.status_code == 401
    assert remote.get(API, headers=_with_cookie(owner)).status_code == 200


def test_a_signed_out_visitor_gets_the_same_item_page_for_any_id(remote: TestClient) -> None:
    item = asyncio.run(remote.app.state.service.add_item(title="secret"))
    known = remote.get(f"/item/{item.id}", follow_redirects=False)
    unknown = remote.get("/item/01NOSUCHITEM000000000000", follow_redirects=False)
    assert known.status_code == unknown.status_code == 200
    for page in (known, unknown):
        assert "/static/item.js" in page.text and "no longer exists" not in page.text
        assert "secret" not in page.text
    missing = "01NOSUCHITEM000000000000"
    assert len(known.text) - len(str(item.id)) == len(unknown.text) - len(missing)


def test_a_signed_in_owner_gets_a_404_page_for_a_missing_item(remote: TestClient) -> None:
    _sign_in(remote)
    r = remote.get("/item/01NOSUCHITEM000000000000", follow_redirects=False)
    assert r.status_code == 404 and "This item no longer exists" in r.text
