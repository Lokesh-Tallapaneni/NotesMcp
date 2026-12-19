"""Images that notes link to on other sites, fetched by this server so nothing else contacts them.

The browser and the phone only ever ask this server for ``/api/v1/media?url=...``. The fetch is
guarded by ``security.public_url`` (public addresses only, the connection pinned to the address that
was checked), each redirect is checked again, and the body must be a small PNG, JPEG, GIF or
WebP by its first bytes (SVG and HTML are never passed on).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Final
from urllib.parse import urljoin

import httpx

from notesmcp.core import limits
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.security.public_url import check_url, pinned_request, resolve_public
from notesmcp.services.attachments import sniff_image_type

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES: Final[int] = limits.MAX_REMOTE_IMAGE_BYTES
MAX_REDIRECTS: Final[int] = 3
MAX_CONCURRENT_FETCHES: Final[int] = 4
_TIMEOUT: Final = httpx.Timeout(5.0, read=8.0)
# The read timeout restarts with every chunk, so one fetch also has an overall limit.
_DEADLINE_SECONDS: Final[float] = 20.0
_USER_AGENT: Final[str] = "NotesMCP-image-preview"
_slots: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None


def _fetch_slots() -> asyncio.Semaphore:
    """The semaphore bounding concurrent fetches on the running loop."""
    global _slots
    loop = asyncio.get_running_loop()
    if _slots is None or _slots[0] is not loop:
        _slots = (loop, asyncio.Semaphore(MAX_CONCURRENT_FETCHES))
    return _slots[1]


async def fetch_image(
    url: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[bytes, str]:
    """The image at ``url`` and its content type; raises if it is unsafe, large or not an image."""
    try:
        async with _fetch_slots():
            async with asyncio.timeout(_DEADLINE_SECONDS):
                return await _fetch(url, transport)
    except TimeoutError as exc:
        logger.info("remote image not fetched", extra={"error": "deadline"})
        raise NotFoundError("the image host took too long") from exc
    except httpx.InvalidURL as exc:
        raise ValidationError(field="url", reason="not a valid web address") from exc
    except httpx.HTTPError as exc:
        logger.info("remote image not fetched", extra={"error": type(exc).__name__})
        raise NotFoundError("the image host could not be reached") from exc


async def _fetch(url: str, transport: httpx.AsyncBaseTransport | None) -> tuple[bytes, str]:
    current = url
    # Identity only, so the size cap counts what the network sent, not a decompressed bomb.
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "image/png,image/jpeg,image/gif,image/webp",
        "Accept-Encoding": "identity",
    }
    async with httpx.AsyncClient(
        timeout=_TIMEOUT, follow_redirects=False, transport=transport, headers=headers
    ) as http:
        for _ in range(MAX_REDIRECTS + 1):
            target, host, port = check_url(current)
            pinned = await resolve_public(host, port)
            request = pinned_request(http, "GET", target, host, port, pinned)
            response = await http.send(request, stream=True)
            try:
                location = response.headers.get("location")
                if response.is_redirect and location:
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise NotFoundError("the image could not be loaded")
                data = bytearray()
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise NotFoundError("the image was sent compressed")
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
