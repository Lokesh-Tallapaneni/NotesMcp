"""Images that notes link to on other sites, served by this server and never fetched by a client."""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Query, Response

from notesmcp.core.errors import NotFoundError
from notesmcp.services import remote_media
from notesmcp.web.deps import Agg

router = APIRouter(prefix="/media", tags=["media"])


@router.get("")
async def remote_image(agg: Agg, url: Annotated[str, Query()]) -> Response:
    """A PNG, JPEG, GIF or WebP from a public web address, fetched here and passed on."""
    if not agg.settings.remote_images:
        raise NotFoundError("images from other sites are turned off")
    body, content_type = await remote_media.fetch_image(url)
    return Response(
        body=body,
        content_type=content_type,
        headers={
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=86400",
        },
    )


__all__ = ["router"]
