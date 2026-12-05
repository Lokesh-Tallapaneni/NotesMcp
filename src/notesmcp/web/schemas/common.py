"""Small replies every domain shares: ok, ok with a detail, and the error shape."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class OkResponse(BaseModel):
    """``{ok: True}`` — the standard no-body-needed success reply."""

    ok: bool = True


class ErrorResponse(BaseModel):
    """Wire shape for a route-level error branch.

    Matches the ``{code, message}`` dicts our JSONResponse error branches
    emit today (webhook_too_large, azure_unconfigured, not_remote, etc.).
    ``extra="allow"`` accommodates the optional fields those branches
    tack on when the caller can act on them (``limit`` on 413,
    ``max`` on the SSE cap 503, ``hint`` on webhook-secret-required).
    """

    code: str
    message: str

    model_config = ConfigDict(extra="allow")


class OkDetailResponse(BaseModel):
    """``{ok: True, detail: ...}`` — success reply carrying a short message."""

    ok: bool = True
    detail: str
