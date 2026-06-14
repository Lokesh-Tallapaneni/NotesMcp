from __future__ import annotations

from notesmcp.security.middleware import (
    _ip_allowed,
    _origin_allowed,
    _request_origin,
)


def test_ip_allowed_empty_means_all() -> None:
    assert _ip_allowed("8.8.8.8", ()) is True


def test_ip_allowed_cidr() -> None:
    assert _ip_allowed("192.168.1.50", ("192.168.1.0/24",)) is True
    assert _ip_allowed("10.0.0.5", ("192.168.1.0/24",)) is False


def test_ip_allowed_invalid_input() -> None:
    assert _ip_allowed("not-an-ip", ("10.0.0.0/8",)) is False
    assert _ip_allowed("", ("10.0.0.0/8",)) is False


def test_ip_allowed_multiple_cidrs() -> None:
    cidrs = ("10.0.0.0/8", "172.16.0.0/12")
    assert _ip_allowed("10.5.5.5", cidrs) is True
    assert _ip_allowed("172.20.1.1", cidrs) is True
    assert _ip_allowed("192.168.1.1", cidrs) is False


def test_origin_allowed_empty_means_all() -> None:
    assert _origin_allowed("http://a", ()) is True


def test_origin_allowed_no_origin_means_all() -> None:
    assert _origin_allowed(None, ("http://a",)) is True


def test_origin_allowed_exact() -> None:
    assert _origin_allowed("http://a", ("http://a",)) is True
    assert _origin_allowed("http://b", ("http://a",)) is False


class _FakeRequest:
    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers


def test_request_origin_uses_origin_header() -> None:
    assert _request_origin(_FakeRequest({"origin": "http://a/"})) == "http://a"  # type: ignore[arg-type]


def test_request_origin_falls_back_to_referer() -> None:
    assert (
        _request_origin(_FakeRequest({"referer": "https://x.com/path"}))  # type: ignore[arg-type]
        == "https://x.com"
    )


def test_request_origin_none_when_neither() -> None:
    assert _request_origin(_FakeRequest({})) is None  # type: ignore[arg-type]


def test_request_origin_invalid_referer_returns_none() -> None:
    assert _request_origin(_FakeRequest({"referer": "not-a-url"})) is None  # type: ignore[arg-type]
