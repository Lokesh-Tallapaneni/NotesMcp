from __future__ import annotations

from notesmcp.core.errors import NotesMCPError


class CredentialsLockedError(NotesMCPError):
    """Master key unavailable; credential store cannot be read or written."""

    code = "credentials_locked"


class CredentialValidationError(NotesMCPError):
    """A credential failed schema validation (missing required, wrong shape)."""

    code = "credential_validation"

    def __init__(self, message: str, *, source: str, field: str) -> None:
        super().__init__(message)
        self.source = source
        self.field = field
