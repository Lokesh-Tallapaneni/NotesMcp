import pytest

from notesmcp.credentials.schema import (
    CredentialField,
    CredentialSchema,
)


def test_field_is_frozen() -> None:
    f = CredentialField(
        key="token",
        env_var="NOTESMCP_GITHUB_TOKEN",
        label="PAT",
        kind="secret",
        required=True,
    )
    with pytest.raises(AttributeError):
        f.key = "other"  # type: ignore[misc]


def test_schema_lookup_by_key() -> None:
    s = CredentialSchema(
        source="github",
        title="GitHub",
        fields=(
            CredentialField("token", "NOTESMCP_GITHUB_TOKEN", "PAT", "secret", True),
            CredentialField("login", "NOTESMCP_GITHUB_LOGIN", "Login", "text", True),
        ),
    )
    assert s.field("token").env_var == "NOTESMCP_GITHUB_TOKEN"
    assert s.field("login").kind == "text"
    with pytest.raises(KeyError):
        s.field("nope")


def test_schema_required_fields() -> None:
    s = CredentialSchema(
        source="x",
        title="X",
        fields=(
            CredentialField("a", "X_A", "A", "text", True),
            CredentialField("b", "X_B", "B", "text", False),
        ),
    )
    assert [f.key for f in s.required_fields()] == ["a"]
