"""Session cookies can be revoked: signing out moves the session epoch every cookie is signed in."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.cache.unified import UnifiedCache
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
    # Only this browser's session ends. Another browser keeps working, and so does nothing else:
    # a copy of the signed-out cookie is refused too (N2).
    assert remote.get(API, headers=_with_cookie(laptop)).status_code == 200
    assert remote.get(API, headers=_with_cookie(phone)).status_code == 401


def test_n2_a_copied_cookie_stops_working_when_its_owner_signs_out(remote: TestClient) -> None:
    copied = _sign_in(remote)
    assert remote.get(API, headers=_with_cookie(copied)).status_code == 200
    remote.post("/settings/logout", follow_redirects=False)
    remote.cookies.clear()
    assert remote.get(API, headers=_with_cookie(copied)).status_code == 401


def test_n2_a_remembered_cookie_is_revoked_for_its_whole_30_days(remote: TestClient) -> None:
    r = remote.post(
        "/settings/login",
        data={"passphrase": PASSPHRASE, "next": "/", "remember": "1"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    copied = str(remote.cookies.get(COOKIE_NAME))
    remote.post("/settings/logout", follow_redirects=False)
    remote.cookies.clear()
    assert remote.get(API, headers=_with_cookie(copied)).status_code == 401


def test_n2_the_sign_out_survives_a_restart(remote: TestClient) -> None:
    copied = _sign_in(remote)
    remote.post("/settings/logout", follow_redirects=False)
    restarted = TestClient(create_app(service=remote.app.state.service))
    assert restarted.get(API, headers=_with_cookie(copied)).status_code == 401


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
    r = remote.delete(
        "/api/v1/settings/sessions",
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
    r = remote.delete("/api/v1/settings/sessions", headers=H)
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


async def test_n2_signed_out_entries_are_dropped_once_their_cookie_would_have_expired() -> None:
    import time as _time
    from unittest.mock import patch

    from notesmcp.security import session

    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    store = AppSettingsStore(cache=cache)
    with patch("time.time", return_value=_time.time() - 3 * 86400):
        old = session.issue(master_key="k")  # 3 days old: a 24 h cookie is long expired
    fresh = session.issue(master_key="k")
    await store.sign_out_session(old)
    assert (await store.snapshot()).signed_out_sessions == frozenset()  # already past its expiry
    await store.sign_out_session(fresh)
    snap = await store.snapshot()
    assert snap.signed_out_sessions == frozenset({session.digest(fresh)})
    async with (
        cache.connect() as conn,
        conn.execute(
            "SELECT COUNT(*) FROM app_settings WHERE key LIKE 'signed_out_session:%'"
        ) as cur,
    ):
        assert (await cur.fetchone())[0] == 1  # the expired row was pruned
    await cache.close()


def test_n2_digest_and_expiry_helpers() -> None:
    from unittest.mock import patch

    from notesmcp.security import session

    with patch("time.time", return_value=1_000_000.0):
        plain = session.issue(master_key="k")
        remembered = session.issue(master_key="k", remember=True)
    assert session.digest(plain) == session.digest(plain) != session.digest(remembered)
    assert session.expires_at(plain) == 1_000_000 + 24 * 3600
    assert session.expires_at(remembered) == 1_000_000 + 30 * 24 * 3600
    assert session.expires_at("not a cookie") is None
    assert (
        session.verify(plain, master_key="k", signed_out=frozenset({session.digest(plain)}))
        is False
    )


def test_n2_a_cookie_issued_before_the_random_part_existed_still_verifies() -> None:
    import base64
    import hmac
    import time
    from hashlib import sha256

    from notesmcp.security import session

    ts = str(int(time.time())).encode("ascii")
    sig = hmac.new(session._session_key("k"), ts, sha256).digest()
    old = base64.urlsafe_b64encode(ts + b"." + sig).decode()
    assert verify(old, master_key="k") is True


def test_n2_two_sign_ins_in_the_same_second_get_different_cookies() -> None:
    assert issue(master_key="k") != issue(master_key="k")


def _signed_out_rows(remote: TestClient) -> int:
    async def count() -> int:
        async with (
            remote.app.state.service.cache.connect() as conn,
            conn.execute(
                "SELECT COUNT(*) FROM app_settings WHERE key LIKE 'signed_out_session:%'"
            ) as cur,
        ):
            return int((await cur.fetchone())[0])

    return asyncio.run(count())


def test_n2_a_forged_cookie_posted_to_sign_out_stores_nothing(remote: TestClient) -> None:
    import base64

    before = _signed_out_rows(remote)
    for i in range(5):
        forged = base64.urlsafe_b64encode(f"r99999999{i:02d}~abc".encode() + b".AAAA").decode()
        remote.cookies.clear()
        r = remote.post("/settings/logout", headers=_with_cookie(forged), follow_redirects=False)
        assert r.status_code == 303
    assert _signed_out_rows(remote) == before


def test_n2_a_cookie_signed_with_another_key_stores_nothing(remote: TestClient) -> None:
    stranger = issue(master_key="not-the-servers-key")
    before = _signed_out_rows(remote)
    remote.cookies.clear()
    remote.post("/settings/logout", headers=_with_cookie(stranger), follow_redirects=False)
    assert _signed_out_rows(remote) == before


def test_n2_signing_out_twice_with_the_same_cookie_stores_one_row(remote: TestClient) -> None:
    copied = _sign_in(remote)
    before = _signed_out_rows(remote)
    remote.post("/settings/logout", headers=_with_cookie(copied), follow_redirects=False)
    remote.post("/settings/logout", headers=_with_cookie(copied), follow_redirects=False)
    assert _signed_out_rows(remote) == before + 1
