from __future__ import annotations

from notesmcp.core.errors import NotesMCPError


class SecurityError(NotesMCPError):
    code = "security_error"


class Forbidden(SecurityError):
    code = "forbidden"

    def __init__(self, *, reason: str) -> None:
        super().__init__(f"forbidden: {reason}")
        self.reason = reason


class SessionExpired(SecurityError):
    code = "session_expired"

    def __init__(self, *, next_path: str) -> None:
        super().__init__("session expired or missing")
        self.next_path = next_path


__all__ = ["Forbidden", "SecurityError", "SessionExpired"]
