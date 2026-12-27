"""C4 (design C04): the phone link, its QR code and the address a phone can actually reach."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qs, urlsplit

import pytest
from veloce import TestClient

from notesmcp.services import connect_phone as cp

API = "/api/v1/api-keys/phone"
OWN = "/api/v1/api-keys/current"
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
    (key,) = authed_client.get("/api/v1/api-keys").json()["items"]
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
    assert body["reachable"] is False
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
    keys = client.get("/api/v1/api-keys").json()["items"]
    return [k for k in keys if k["label"] == cp.PHONE_LABEL and not k["revoked_at"]]


def test_n3_a_server_that_listens_on_this_computer_only_says_so_and_makes_no_key(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    assert authed_client.app.state.settings.web_host == "127.0.0.1"  # the default
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["reachable"] is False
    assert body["link"] is None and body["qr_svg"] is None and body["key_prefix"] is None
    assert _phone_keys(authed_client) == []


def test_n3_a_server_bound_to_one_address_offers_only_that_address(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55", "100.64.0.5"]))
    authed_client.app.state.settings.web_host = "100.64.0.5"
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["address"].startswith("http://100.64.0.5:")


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


def _token(body: dict[str, object]) -> str:
    return parse_qs(urlsplit(str(body["link"])).query)["key"][0]


@pytest.fixture
def owner(authed_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(cp, "local_addresses", _found(["192.0.2.55"]))
    authed_client.app.state.settings.web_host = "0.0.0.0"
    return authed_client


def _name(client: TestClient, token: str, name: object) -> int:
    phone = TestClient(client.app)
    auth = {"Authorization": f"Bearer {token}"}
    return phone.patch(OWN, json={"device_name": name}, headers=auth).status_code


def test_one_more_phone_gets_its_own_key_and_the_first_keeps_working(owner: TestClient) -> None:
    first, auth = _connect(owner), {"Authorization": ""}
    auth["Authorization"] = f"Bearer {_token(first)}"
    phone = TestClient(owner.app)
    assert phone.get("/api/ui/nav/counts", headers=auth).status_code == 200
    second = _connect(owner, admin=True)
    assert second["link"]
    assert {k["prefix"]: k["scope"] for k in _phone_keys(owner)} == {
        first["key_prefix"]: "write",
        second["key_prefix"]: "admin",
    }
    assert phone.get("/api/ui/nav/counts", headers=auth).status_code == 200


def test_the_page_can_ask_whether_a_phone_reaches_the_server_without_making_a_key(
    owner: TestClient,
) -> None:
    host = {"Host": "127.0.0.1:8765"}
    assert owner.get(API, headers=host).json() == {
        "reachable": True,
        "address": "http://192.0.2.55:8765",
    }
    owner.app.state.settings.web_host = "127.0.0.1"
    assert owner.get(API, headers=host).json()["reachable"] is False
    assert _phone_keys(owner) == []
    assert TestClient(owner.app).get(API).status_code == 401


def test_the_code_scales_to_the_box_it_is_drawn_in(owner: TestClient) -> None:
    # Sized by the page: without a viewBox a smaller box would cut the code off.
    svg = str(_connect(owner)["qr_svg"])
    assert "viewBox=" in svg and " width=" not in svg


def test_a_phone_names_its_own_key(owner: TestClient) -> None:
    made = _connect(owner)
    (key,) = _phone_keys(owner)
    assert key["phone"] is True and key["device_name"] is None
    assert _name(owner, _token(made), "  Pixel\n 8 ") == 204
    assert _phone_keys(owner)[0]["device_name"] == "Pixel 8"
    assert _name(owner, _token(made), "Work phone") == 204
    assert _phone_keys(owner)[0]["device_name"] == "Work phone"


@pytest.mark.parametrize("name", ["", "  \n ", "x" * 61, 7, None])
def test_a_phone_name_that_is_empty_too_long_or_not_text_is_refused(
    owner: TestClient, name: object
) -> None:
    assert _name(owner, _token(_connect(owner)), name) == 422
    assert _phone_keys(owner)[0]["device_name"] is None


def test_only_a_phone_key_can_be_named(owner: TestClient) -> None:
    body = {"label": "Report bot", "scope": "write", "kind": "agent"}
    token = owner.post("/api/v1/api-keys", json=body).json()["token"]
    assert _name(owner, token, "Pixel 8") == 422
    (key,) = owner.get("/api/v1/api-keys").json()["items"]
    assert key["phone"] is False and key["device_name"] is None
