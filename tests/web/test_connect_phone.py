"""C4 (design C04): the phone link, its QR code and the address a phone can actually reach."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qs, urlsplit

import pytest
from veloce import TestClient

from notesmcp.services import connect_phone as cp

API = "/api/v1/settings/connect-phone"
KEY_RE = re.compile(r"nmcp_[A-Za-z0-9._-]{1,200}")  # what the Android app accepts (DeepLink.kt)
ADDRESS_RE = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)


def _found(addresses: list[str]) -> Callable[[], Awaitable[list[str]]]:
    async def local_addresses() -> list[str]:
        return addresses

    return local_addresses


def test_s01_the_link_carries_the_address_and_key_the_app_parser_accepts() -> None:
    link = cp.deep_link("http://192.168.1.20:8765/", "nmcp_AbC123.sec-ret_9")
    parts = urlsplit(link)
    assert (parts.scheme, parts.netloc, parts.path) == ("notesmcp", "connect", "")
    query = parse_qs(parts.query, strict_parsing=True)
    assert set(query) == {"url", "key"}
    assert query["url"] == ["http://192.168.1.20:8765"] and ADDRESS_RE.fullmatch(query["url"][0])
    assert KEY_RE.fullmatch(query["key"][0])


def test_s01_the_qr_code_is_an_svg_with_a_title_for_screen_readers() -> None:
    svg = cp.qr_svg(cp.deep_link("http://192.0.2.10:8765", "nmcp_x.y"))
    assert svg.startswith("<svg") and "QR code to connect the phone" in svg


@pytest.mark.parametrize(
    ("base", "candidates", "expected", "reachable"),
    [
        ("http://127.0.0.1:8765/", ["192.168.1.20"], "http://192.168.1.20:8765", True),
        ("http://localhost:8765", ["198.51.100.4"], "http://198.51.100.4:8765", True),
        ("http://127.0.0.1:8765", [], "http://127.0.0.1:8765", False),
        ("https://notes.example.com/", ["192.168.1.20"], "https://notes.example.com", True),
        ("http://203.0.113.7:9000", [], "http://203.0.113.7:9000", True),
    ],
)
def test_s02_a_loopback_page_is_swapped_for_an_address_a_phone_can_reach(
    base: str, candidates: list[str], expected: str, reachable: bool
) -> None:
    assert cp.phone_base_url(base, candidates) == (expected, reachable)


def test_s02_local_addresses_never_include_loopback_or_link_local() -> None:
    for address in asyncio.run(cp.local_addresses()):
        assert not address.startswith(("127.", "169.254."))


def test_s03_the_endpoint_makes_a_person_key_and_returns_a_working_link(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    authed_client.app.state.settings.web_host = "0.0.0.0"  # listens on every interface
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["reachable"] is True and body["address"].startswith("http://192.0.2.55:")
    assert body["qr_svg"].startswith("<svg")
    query = parse_qs(urlsplit(body["link"]).query)
    token = query["key"][0]
    assert KEY_RE.fullmatch(token) and token.startswith("nmcp_" + body["key_prefix"])
    (key,) = authed_client.get("/api/v1/settings/api-keys").json()["items"]
    assert (key["kind"], key["scope"], key["label"]) == ("person", "write", cp.PHONE_LABEL)
    fresh = TestClient(authed_client.app)
    assert (
        fresh.get("/api/ui/nav/counts", headers={"Authorization": f"Bearer {token}"}).status_code
        == 200
    )


def test_s03_without_any_reachable_address_it_says_so(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found([]))
    authed_client.app.state.settings.web_host = "0.0.0.0"
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["reachable"] is False and body["other_addresses"] == []
    assert body["link"] is None and body["qr_svg"] is None


def test_s04_it_needs_a_session(client: TestClient) -> None:
    assert client.post(API, json={}).status_code == 401


@pytest.mark.parametrize(
    ("bind", "candidates", "expected"),
    [
        ("127.0.0.1", ["192.0.2.55"], []),
        ("localhost", ["192.0.2.55"], []),
        ("::1", ["192.0.2.55"], []),
        ("0.0.0.0", ["192.0.2.55", "100.64.0.5"], ["192.0.2.55", "100.64.0.5"]),
        ("::", ["192.0.2.55"], ["192.0.2.55"]),
        ("100.64.0.5", ["192.0.2.55", "100.64.0.5"], ["100.64.0.5"]),
    ],
)
def test_n3_only_addresses_the_server_listens_on_are_offered(
    bind: str, candidates: list[str], expected: list[str]
) -> None:
    assert cp.reachable_addresses(bind, candidates) == expected


def _phone_keys(client: TestClient) -> list[dict[str, object]]:
    keys = client.get("/api/v1/settings/api-keys").json()["items"]
    return [k for k in keys if k["label"] == cp.PHONE_LABEL and not k["revoked_at"]]


def test_n3_a_server_that_listens_on_this_computer_only_says_so_and_makes_no_key(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    assert authed_client.app.state.settings.web_host == "127.0.0.1"  # the default
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["reachable"] is False
    assert body["link"] is None and body["qr_svg"] is None and body["key_prefix"] is None
    assert "My home network" in body["note"]
    assert _phone_keys(authed_client) == []


def test_n3_a_server_bound_to_one_address_offers_only_that_address(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55", "100.64.0.5"]))
    authed_client.app.state.settings.web_host = "100.64.0.5"
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["address"].startswith("http://100.64.0.5:")
    assert all("192.0.2.55" not in a for a in body["other_addresses"])


def test_n3_showing_the_code_again_replaces_an_unused_key_instead_of_piling_up(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    authed_client.app.state.settings.web_host = "0.0.0.0"
    prefixes = [
        authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()["key_prefix"]
        for _ in range(3)
    ]
    assert len(set(prefixes)) == 3
    live = _phone_keys(authed_client)
    assert [k["prefix"] for k in live] == [prefixes[-1]]


def _connect(client: TestClient, **body: object) -> dict[str, object]:
    out: dict[str, object] = client.post(API, json=body, headers={"Host": "127.0.0.1:8765"}).json()
    return out


def test_a_phone_may_be_given_an_admin_key_to_run_agents(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    authed_client.app.state.settings.web_host = "0.0.0.0"
    _connect(authed_client, admin=True)
    (key,) = _phone_keys(authed_client)
    assert key["scope"] == "admin"


def test_asking_for_admin_replaces_a_write_key_in_use_instead_of_keeping_it(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    authed_client.app.state.settings.web_host = "0.0.0.0"
    first = _connect(authed_client)
    token = parse_qs(urlsplit(str(first["link"])).query)["key"][0]
    fresh = TestClient(authed_client.app)
    auth = {"Authorization": f"Bearer {token}"}
    assert fresh.get("/api/ui/nav/counts", headers=auth).status_code == 200  # the phone uses it
    again = _connect(authed_client, admin=True)
    assert again["kept"] is None and again["link"]  # a new code, not "already connected"
    scopes = sorted(str(k["scope"]) for k in _phone_keys(authed_client))
    assert scopes == ["admin", "write"]  # the old phone works until the new code is scanned
    assert fresh.get("/api/ui/nav/counts", headers=auth).status_code == 200
