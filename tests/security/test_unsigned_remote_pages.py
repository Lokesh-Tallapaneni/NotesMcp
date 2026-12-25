"""A browser on another computer that is not signed in is sent to sign-in, whatever Access says.

With "anyone on this computer" a page used to load for a remote browser and then sit on "Loading..."
because every data call behind it was refused.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from veloce import TestClient

from notesmcp.security import api_key_middleware as akmw
from notesmcp.security import api_keys as ak
from notesmcp.security.trust import TrustPolicy
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

PASSPHRASE = "test-passphrase-for-unsigned-remote-pages"
PAGES = ["/inbox", "/today", "/tasks", "/projects", "/activity"]


def _client(monkeypatch: pytest.MonkeyPatch, *, remote: bool) -> TestClient:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    monkeypatch.delenv("NOTESMCP_REQUIRE_AUTH", raising=False)
    if remote:
        monkeypatch.setattr(TrustPolicy, "is_local", lambda _self, _client, _headers: False)
        monkeypatch.setattr(akmw, "_is_loopback_client", lambda _req: False)
    svc = asyncio.run(_build_aggregator())
    asyncio.run(ak.mint(svc.cache, label="existing", scope="write"))
    return TestClient(create_app(service=svc))


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    yield _client(monkeypatch, remote=True)


@pytest.fixture
def local(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    yield _client(monkeypatch, remote=False)


@pytest.mark.parametrize("path", PAGES)
def test_a_remote_browser_that_is_not_signed_in_is_sent_to_sign_in(
    remote: TestClient, path: str
) -> None:
    r = remote.get(path, follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == f"/settings/login?next={path}"


@pytest.mark.parametrize("path", PAGES)
def test_a_page_on_this_computer_still_opens_without_signing_in(
    local: TestClient, path: str
) -> None:
    assert local.get(path, follow_redirects=False).status_code == 200


def test_a_remote_browser_that_signed_in_gets_its_pages(remote: TestClient) -> None:
    signed = remote.post(
        "/settings/login", data={"passphrase": PASSPHRASE, "next": "/inbox"}, follow_redirects=False
    )
    assert signed.status_code == 303
    assert remote.get("/inbox", follow_redirects=False).status_code == 200


def test_the_sign_in_page_and_static_files_stay_reachable_from_another_computer(
    remote: TestClient,
) -> None:
    assert remote.get("/settings/login", follow_redirects=False).status_code == 200
    assert remote.get("/static/ds.css", follow_redirects=False).status_code == 200


def test_api_calls_from_another_computer_still_answer_with_a_refusal_not_a_redirect(
    remote: TestClient,
) -> None:
    r = remote.get(
        "/api/ui/nav/counts", headers={"X-Requested-With": "NotesMCP"}, follow_redirects=False
    )
    assert r.status_code == 401
