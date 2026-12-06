"""Small replies every domain shares: ok, ok with a detail, and the error shape."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from notesmcp.web.schemas._base import WireModel


class OkResponse(WireModel):
    """``{ok: True}`` — the standard no-body-needed success reply."""

    ok: bool = True


class ErrorResponse(WireModel):
    """Every error body: ``{code, message, details}``; ``details`` is ``{}`` when empty."""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class OkDetailResponse(WireModel):
    """``{ok: True, detail: ...}`` — success reply carrying a short message."""

    ok: bool = True
    detail: str
