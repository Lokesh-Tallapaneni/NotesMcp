from __future__ import annotations

from typing import ClassVar

from notesmcp.core.errors import NotesMCPError


class SecurityError(NotesMCPError):
    code: ClassVar[str] = "security_error"
    status: ClassVar[int] = 403


class Forbidden(SecurityError):
    """Answered by its own handler with a bare ``{"error": reason}`` body."""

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


__all__ = ["Forbidden", "SecurityError", "SessionExpired"]
