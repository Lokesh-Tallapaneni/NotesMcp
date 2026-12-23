"""A keyless loopback caller is trusted, but a page in the user's own browser is not."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from veloce import LiveServer

from notesmcp.security.browser_guard import cross_site_refusal, host_refusal
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

_PATH = "/api/v1/sources"
_WRITE = "/api/v1/messages/peers/me"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NOTESMCP_TRUST_PROXY_HEADERS", "NOTESMCP_ALLOWED_HOSTS", "NOTESMCP_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
async def server() -> AsyncIterator[LiveServer]:
    app = create_app(service=await _build_aggregator())
    async with LiveServer(app) as live:
        yield live


async def test_a_plain_local_client_still_works(server: LiveServer) -> None:
    assert (await server.get(_PATH)).status_code == 200
    assert (await server.post(_WRITE, json={"display_name": "x"})).status_code == 200


async def test_a_foreign_host_name_is_refused_for_reads_and_writes(server: LiveServer) -> None:
    rebound = {"Host": "evil.example"}
    read = await server.get(_PATH, headers=rebound)
    write = await server.post(_WRITE, json={"display_name": "x"}, headers=rebound)
    assert (read.status_code, write.status_code) == (403, 403)
    assert read.json()["code"] == "browser_request_refused"


@pytest.mark.parametrize("name", ["testserver", "testclient"])
async def test_the_test_clients_names_are_not_trusted_unless_declared(
    server: LiveServer, name: str
) -> None:
    # Rebinding "testserver" to 127.0.0.1 gave a page keyless admin.
    response = await server.get("/api/v1/messages/peers/me", headers={"Host": name})
    assert (response.status_code, response.json()["code"]) == (403, "browser_request_refused")


async def test_a_declared_host_name_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    # A setting the server starts with, so it is set before the app is built.
    monkeypatch.setenv("NOTESMCP_ALLOWED_HOSTS", "notes.lan, other.lan")
    async with LiveServer(create_app(service=await _build_aggregator())) as server:
        assert (await server.get(_PATH, headers={"Host": "notes.lan:8765"})).status_code == 200
        assert (await server.get(_PATH, headers={"Host": "evil.example"})).status_code == 403


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
async def test_a_write_a_browser_marks_as_from_another_site_is_refused(
    server: LiveServer, site: str
) -> None:
    response = await server.post(_WRITE, headers={"Sec-Fetch-Site": site})
    assert response.status_code == 403
    assert response.json()["code"] == "browser_request_refused"


async def test_a_write_from_another_origin_is_refused(server: LiveServer) -> None:
    response = await server.post(_WRITE, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403


async def test_a_write_from_the_servers_own_pages_is_allowed(server: LiveServer) -> None:
    own = {"Sec-Fetch-Site": "same-origin", "Origin": f"http://127.0.0.1:{server.port}"}
    response = await server.post(_WRITE, json={"display_name": "x"}, headers=own)
    assert response.status_code == 200


async def test_a_cross_site_read_is_not_a_write_so_only_the_host_is_checked(
    server: LiveServer,
) -> None:
    assert (await server.get(_PATH, headers={"Sec-Fetch-Site": "cross-site"})).status_code == 200


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("127.0.0.1:8765", None),
        ("localhost", None),
        ("[::1]:8765", None),
        ("LOCALHOST:80", None),
        ("evil.example", "evil.example"),
        ("127.0.0.1.evil.example", "127.0.0.1.evil.example"),
        ("", "(missing)"),
    ],
)
def test_host_names_are_read_without_their_port(header: str, expected: str | None) -> None:
    reason = host_refusal({"host": header}, allowed=frozenset())
    assert (reason is None) == (expected is None)
    if expected is not None:
        assert expected in (reason or "")


def test_origin_rules() -> None:
    host = {"host": "127.0.0.1:8765"}
    assert cross_site_refusal(host) is None
    assert cross_site_refusal({**host, "origin": "http://127.0.0.1:8765"}) is None
    assert cross_site_refusal({**host, "origin": "http://evil.example"}) is not None
    assert cross_site_refusal({**host, "origin": "null"}) is not None
    assert cross_site_refusal({**host, "sec-fetch-site": "same-origin"}) is None
