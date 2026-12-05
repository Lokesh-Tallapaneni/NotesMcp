"""Small replies every domain shares: ok, ok with a detail, and the error shape."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel, omit_none


class OkResponse(WireModel):
    """``{ok: True}`` — the standard no-body-needed success reply."""

    ok: bool = True


class ErrorDetailsResponse(WireModel):
    """Which source a refused webhook delivery was for."""

    source: str


class ErrorResponse(WireModel):
    """Wire shape for a route-level error branch (``{code, message}``).

    The optional fields appear only where the caller can act on them: ``limit`` on the webhook
    413, ``max`` on the SSE cap 503, ``details`` on webhook-secret-required.
    """

    code: str
    message: str
    limit: int | None = omit_none()
    max: int | None = omit_none()
    details: ErrorDetailsResponse | None = omit_none()


class OkDetailResponse(WireModel):
    """``{ok: True, detail: ...}`` — success reply carrying a short message."""

    ok: bool = True
    detail: str
