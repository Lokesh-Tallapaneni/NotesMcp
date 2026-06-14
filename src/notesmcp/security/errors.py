from __future__ import annotations

from notesmcp.core.errors import NotesMCPError


class SecurityError(NotesMCPError):
    code = "security_error"


class Forbidden(SecurityError):
    code = "forbidden"


class SessionExpired(SecurityError):
    code = "session_expired"
