"""Remote images are fetched by the server under a strict guard (design: previews in notes)."""

from __future__ import annotations

import asyncio
import gzip
from collections.abc import AsyncIterator

import httpx
import pytest

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.security import public_url
from notesmcp.services import remote_media

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PUBLIC = "93.184.216.34"  # personal-scan: allow


@pytest.fixture
def public_host(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make example.com resolve to a public address; literals keep going through the real check."""
    seen: list[str] = []
    real = public_url.resolve_public

    async def resolve(host: str, port: int) -> str:
        seen.append(host)
        return PUBLIC if host.endswith("example.com") else await real(host, port)

    monkeypatch.setattr(remote_media, "resolve_public", resolve)
    return seen


def _transport(handler):  # type: ignore[no-untyped-def]
    return httpx.MockTransport(handler)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/a.png",
        "http://localhost/a.png",
        "http://10.1.2.3/a.png",
        "http://192.168.0.10/a.png",
        "http://172.16.0.1/a.png",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.100.100.200/latest/meta-data/",  # personal-scan: allow
        "http://100.64.0.1/a.png",
        "http://0.0.0.0/a.png",
        "http://[::1]/a.png",
        "http://[::ffff:127.0.0.1]/a.png",
        "http://[fe80::1]/a.png",
        "http://[fd00::1]/a.png",
        "http://224.0.0.1/a.png",
    ],
)
async def test_internal_addresses_are_refused(url: str) -> None:
    with pytest.raises(ValidationError):
        await remote_media.fetch_image(url, transport=_transport(lambda r: httpx.Response(200)))


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/a.png",
        "gopher://example.com/",
        "javascript:alert(1)",
        "data:image/png;base64,AAAA",
        "http://user:pw@example.com/a.png",
        "https:///nohost",
        "http://example.com/" + "a" * 2100,
    ],
)
async def test_only_plain_http_and_https_addresses_are_fetched(url: str) -> None:
    with pytest.raises(ValidationError):
        await remote_media.fetch_image(url, transport=_transport(lambda r: httpx.Response(200)))


async def test_a_name_that_resolves_to_a_private_address_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def getaddrinfo(host, port, **kw):  # type: ignore[no-untyped-def]
        return [(2, 1, 6, "", ("10.0.0.7", port)), (2, 1, 6, "", (PUBLIC, port))]

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "getaddrinfo", getaddrinfo)
    with pytest.raises(ValidationError):
        await remote_media.fetch_image(
            "http://rebind.example.net/a.png", transport=_transport(lambda r: httpx.Response(200))
        )


async def test_a_public_image_is_fetched_over_the_checked_address(public_host: list[str]) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=PNG, headers={"content-type": "text/html"})

    body, kind = await remote_media.fetch_image(
        "https://img.example.com/cat.png?x=1", transport=_transport(handler)
    )
    assert (body, kind) == (PNG, "image/png")  # the type comes from the bytes, not the header
    assert seen[0].url.host == PUBLIC and seen[0].headers["host"] == "img.example.com"
    assert "Cookie" not in seen[0].headers and "Authorization" not in seen[0].headers


async def test_a_redirect_into_the_internal_network_is_refused(public_host: list[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/"})

    with pytest.raises(ValidationError):
        await remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler))


async def test_a_redirect_to_another_public_image_is_followed(public_host: list[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "a.example.com":
            return httpx.Response(301, headers={"location": "https://b.example.com/y.png"})
        return httpx.Response(200, content=PNG)

    _, kind = await remote_media.fetch_image(
        "http://a.example.com/x.png", transport=_transport(handler)
    )
    assert kind == "image/png" and "b.example.com" in public_host


async def test_a_redirect_loop_stops(public_host: list[str]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://a.example.com/again"})

    with pytest.raises(NotFoundError):
        await remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler))


@pytest.mark.parametrize(
    "content",
    [
        b"<html><script>alert(1)</script></html>",
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        b"%PDF-1.4 not an image",
        b"",
    ],
)
async def test_only_real_raster_images_are_passed_on(
    public_host: list[str], content: bytes
) -> None:
    handler = lambda r: httpx.Response(200, content=content, headers={"content-type": "image/png"})  # noqa: E731
    with pytest.raises(NotFoundError):
        await remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler))


async def test_a_large_image_and_a_missing_one_are_refused(public_host: list[str]) -> None:
    big = PNG + b"\x00" * remote_media.MAX_IMAGE_BYTES
    with pytest.raises(NotFoundError):
        await remote_media.fetch_image(
            "http://a.example.com/x.png",
            transport=_transport(lambda r: httpx.Response(200, content=big)),
        )
    with pytest.raises(NotFoundError):
        await remote_media.fetch_image(
            "http://a.example.com/x.png",
            transport=_transport(lambda r: httpx.Response(404)),
        )


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("slow"),
        httpx.ReadTimeout("slow"),
        httpx.RemoteProtocolError("closed early"),
    ],
    ids=lambda e: type(e).__name__,
)
async def test_an_unreachable_image_host_is_a_clean_not_found(
    public_host: list[str], error: httpx.HTTPError
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(NotFoundError, match="could not be reached"):
        await remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler))


@pytest.mark.parametrize(
    "address",
    [
        "64:ff9b::7f00:1",
        "64:ff9b::a9fe:a9fe",
        "64:ff9b::a00:1",
        "::127.0.0.1",
        "::a9fe:a9fe",
        "::ffff:0:a00:1",
    ],
)
def test_an_ipv6_address_carrying_an_internal_ipv4_is_not_public(address: str) -> None:
    assert public_url.is_public(address) is False


@pytest.mark.parametrize(
    "address",
    [
        "64:ff9b::808:808",
        "2606:4700::1111",
        PUBLIC,
        "192.0.0.9",  # personal-scan: allow
        "192.0.0.10",  # personal-scan: allow
    ],
)
def test_a_public_address_stays_public(address: str) -> None:
    assert public_url.is_public(address) is True


@pytest.mark.parametrize(
    "address",
    [
        "100.100.100.200",  # personal-scan: allow
        "100.64.0.1",
        "169.254.169.254",
        "127.0.0.1",
        "fd00::1",
    ],  # personal-scan: allow
)
def test_a_reserved_address_is_refused_even_if_is_global_is_wrong(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    """CPython before 3.11.9 / 3.12.3 (CVE-2024-4032) wrongly reported 100.64.0.0/10 as global,
    and cloud metadata lives there. The explicit denylist must refuse these whatever the
    interpreter's ``is_global`` says, so forcing ``is_global`` True must not let them through."""
    import ipaddress

    monkeypatch.setattr(ipaddress.IPv4Address, "is_global", property(lambda self: True))
    monkeypatch.setattr(ipaddress.IPv6Address, "is_global", property(lambda self: True))
    assert public_url.is_public(address) is False
    # A genuinely public address is still allowed.
    assert public_url.is_public("8.8.8.8") is True


@pytest.mark.parametrize(
    ("address", "local"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("192.168.1.20", True),
        ("100.64.0.1", True),
        ("fd00::1", True),
        ("::ffff:10.0.0.5", True),
        ("::ffff:127.0.0.1", True),
        (PUBLIC, False),
        # Neither public nor on the person's network: no plain http with secrets.
        ("192.0.0.9", False),  # personal-scan: allow
        ("198.18.0.1", False),  # personal-scan: allow
        ("240.0.0.1", False),  # personal-scan: allow
        ("224.0.0.1", False),
    ],
)
def test_only_this_computer_and_its_network_are_local(address: str, local: bool) -> None:
    assert public_url.is_on_local_network(address) is local


async def test_the_image_is_asked_for_uncompressed(public_host: list[str]) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=PNG)

    await remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler))
    assert seen[0].headers["accept-encoding"] == "identity"


async def test_a_compressed_body_is_not_decompressed(public_host: list[str]) -> None:
    packed = gzip.compress(PNG + b"\x00" * 100_000)
    handler = lambda r: httpx.Response(200, content=packed, headers={"content-encoding": "gzip"})  # noqa: E731
    with pytest.raises(NotFoundError):
        await remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler))


async def test_a_body_that_trickles_in_stops_at_the_deadline(
    public_host: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(remote_media, "_DEADLINE_SECONDS", 0.2)

    async def trickle() -> AsyncIterator[bytes]:
        yield PNG
        while True:
            await asyncio.sleep(0.05)
            yield b"\x00"

    handler = lambda r: httpx.Response(200, content=trickle())  # noqa: E731
    with pytest.raises(NotFoundError, match="took too long"):
        await asyncio.wait_for(
            remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler)),
            timeout=5,
        )


async def test_fetches_run_a_few_at_a_time(
    public_host: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(remote_media, "MAX_CONCURRENT_FETCHES", 2)
    monkeypatch.setattr(remote_media, "_slots", None)
    in_flight = peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return httpx.Response(200, content=PNG)

    results = await asyncio.gather(
        *(
            remote_media.fetch_image("http://a.example.com/x.png", transport=_transport(handler))
            for _ in range(6)
        )
    )
    assert len(results) == 6 and peak == 2


async def test_an_address_httpx_cannot_parse_is_a_validation_error() -> None:
    with pytest.raises(ValidationError):
        await remote_media.fetch_image(
            "http://exa mple.com/a.png", transport=_transport(lambda r: httpx.Response(200))
        )
