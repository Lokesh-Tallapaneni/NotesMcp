from __future__ import annotations

from typing import Any, ClassVar

from veloce import JSONResponse

from notesmcp.core.errors import NotesMCPError


def error_response(
    code: str,
    message: str,
    status: int,
    *,
    details: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    """The one error body the gates answer with: ``{code, message, details}``.

    ``extra`` adds top-level keys an older client may still read.
    """
    body = {"code": code, "message": message, "details": details or {}, **(extra or {})}
    return JSONResponse(body, status_code=status)


class SecurityError(NotesMCPError):
    code: ClassVar[str] = "security_error"
    status: ClassVar[int] = 403


class Forbidden(SecurityError):
    """Answered by its own handler with the ``forbidden`` error body."""

    code: ClassVar[str] = "forbidden"

    def __init__(self, *, reason: str) -> None:
        super().__init__(f"forbidden: {reason}")
        self.reason = reason


class SessionExpired(SecurityError):
    """Answered by its own handler with a redirect to the sign-in page."""

    code: ClassVar[str] = "session_expired"
    status: ClassVar[int] = 303

    def __init__(self, *, next_path: str) -> None:
        super().__init__("session expired or missing")
        self.next_path = next_path


__all__ = ["Forbidden", "SecurityError", "SessionExpired", "error_response"]
