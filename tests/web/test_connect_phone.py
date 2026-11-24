"""C4 (design C04): the phone link, its QR code and the address a phone can actually reach."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from veloce import TestClient

from notesmcp.services import connect_phone as cp

API = "/api/v1/settings/connect-phone"
KEY_RE = re.compile(r"nmcp_[A-Za-z0-9._-]{1,200}")  # what the Android app accepts (DeepLink.kt)
ADDRESS_RE = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)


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
    for address in cp.local_addresses():
        assert not address.startswith(("127.", "169.254."))


def test_s03_the_endpoint_makes_a_person_key_and_returns_a_working_link(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", lambda: ["192.0.2.55"])
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["reachable"] is True and body["address"].startswith("http://192.0.2.55:")
    assert body["qr_svg"].startswith("<svg")
    query = parse_qs(urlsplit(body["link"]).query)
    token = query["key"][0]
    assert KEY_RE.fullmatch(token) and token.startswith("nmcp_" + body["key_prefix"])
    (key,) = authed_client.get("/api/v1/settings/api-keys").json()["keys"]
    assert (key["kind"], key["scope"], key["label"]) == ("person", "write", cp.PHONE_LABEL)
    fresh = TestClient(authed_client.app)
    assert (
        fresh.get("/api/v1/nav/counts", headers={"Authorization": f"Bearer {token}"}).status_code
        == 200
    )


def test_s03_without_any_reachable_address_it_says_so(
    authed_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cp, "local_addresses", lambda: [])
    body = authed_client.post(API, json={}, headers={"Host": "127.0.0.1:8765"}).json()
    assert body["reachable"] is False and body["other_addresses"] == []


def test_s04_it_needs_a_session(client: TestClient) -> None:
    assert client.post(API, json={}).status_code == 401
