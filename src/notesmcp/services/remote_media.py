"""Images that notes link to on other sites, fetched by this server so nothing else contacts them.

The browser and the phone only ever ask this server for ``/api/v1/media?url=...``. The fetch is
guarded: http(s) only, no credentials in the URL, every address the host resolves to must be public
(the connection is pinned to that address, so a changed DNS answer cannot redirect it), each
redirect is checked again, and the body must be a small PNG, JPEG, GIF or WebP by its first bytes
(SVG and HTML are never passed on).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
from typing import Final
from urllib.parse import urljoin, urlsplit

import httpx

from notesmcp.core import limits
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.services.attachments import sniff_image_type

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES: Final[int] = limits.MAX_REMOTE_IMAGE_BYTES
MAX_REDIRECTS: Final[int] = 3
MAX_URL_LEN: Final[int] = 2000
_TIMEOUT: Final = httpx.Timeout(5.0, read=8.0)
_USER_AGENT: Final[str] = "NotesMCP-image-preview"
_BAD_HOST_CHARS: Final = re.compile(r"[\s\x00-\x1f\x7f/\\@]")


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def _resolve(host: str, port: int) -> str:
    """The first address ``host`` resolves to, after checking that all of them are public."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise NotFoundError(f"could not resolve {host}") from exc
    addresses = [str(info[4][0]).split("%")[0] for info in infos]
    if not addresses or not all(_public(a) for a in addresses):
        raise ValidationError(field="url", reason="that address is not a public web server")
    return addresses[0]


def _checked(url: str) -> tuple[httpx.URL, str, int]:
    if len(url) > MAX_URL_LEN:
        raise ValidationError(field="url", reason=f"must be <= {MAX_URL_LEN} chars")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValidationError(field="url", reason="must be an http or https address")
    if parts.username or parts.password:
        raise ValidationError(field="url", reason="must not contain credentials")
    if _BAD_HOST_CHARS.search(parts.hostname):
        raise ValidationError(field="url", reason="not a valid web address")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return httpx.URL(url), parts.hostname, port


async def fetch_image(
    url: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[bytes, str]:
    """The image at ``url`` and its content type; raises if it is unsafe, large or not an image."""
    try:
        return await _fetch(url, transport)
    except httpx.InvalidURL as exc:
        raise ValidationError(field="url", reason="not a valid web address") from exc
    except httpx.HTTPError as exc:
        logger.info("remote image not fetched", extra={"error": type(exc).__name__})
        raise NotFoundError("the image host could not be reached") from exc


async def _fetch(url: str, transport: httpx.AsyncBaseTransport | None) -> tuple[bytes, str]:
    current = url
    headers = {"User-Agent": _USER_AGENT, "Accept": "image/png,image/jpeg,image/gif,image/webp"}
    async with httpx.AsyncClient(
        timeout=_TIMEOUT, follow_redirects=False, transport=transport, headers=headers
    ) as http:
        for _ in range(MAX_REDIRECTS + 1):
            target, host, port = _checked(current)
            pinned = await _resolve(host, port)
            request = http.build_request(
                "GET",
                target.copy_with(host=pinned),
                headers={"Host": host if port in (80, 443) else f"{host}:{port}"},
                extensions={"sni_hostname": host},
            )
            response = await http.send(request, stream=True)
            try:
                location = response.headers.get("location")
                if response.is_redirect and location:
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise NotFoundError("the image could not be loaded")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_IMAGE_BYTES:
                        raise NotFoundError("the image is larger than 5 MB")
            finally:
                await response.aclose()
            kind = sniff_image_type(bytes(data))
            if kind is None:
                raise NotFoundError("that address is not a PNG, JPEG, GIF or WebP image")
            return bytes(data), kind
    raise NotFoundError("too many redirects")
