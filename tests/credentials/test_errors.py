from notesmcp.core.errors import NotesMCPError
from notesmcp.credentials.errors import (
    CredentialsLockedError,
    CredentialValidationError,
)


def test_locked_inherits_root() -> None:
    err = CredentialsLockedError("master key not set")
    assert isinstance(err, NotesMCPError)
    assert err.code == "credentials_locked"


def test_validation_carries_source_and_field() -> None:
    err = CredentialValidationError("missing required field", source="github", field="token")
    assert err.source == "github"
    assert err.field == "token"
    assert err.code == "credential_validation"
