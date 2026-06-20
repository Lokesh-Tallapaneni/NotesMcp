import pytest

from notesmcp.credentials.errors import CredentialValidationError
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


def _f(key: str, env: str, label: str, kind: str, required: bool) -> CredentialField:
    return CredentialField(
        key=key,
        env_var=env,
        label=label,
        kind=kind,  # type: ignore[arg-type]
        required=required,
    )


def test_schema_lookup_by_key() -> None:
    s = CredentialSchema(
        source="github",
        title="GitHub",
        fields=(
            _f("token", "NOTESMCP_GITHUB_TOKEN", "PAT", "secret", True),
            _f("login", "NOTESMCP_GITHUB_LOGIN", "Login", "text", True),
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
            _f("a", "X_A", "A", "text", True),
            _f("b", "X_B", "B", "text", False),
        ),
    )
    assert [f.key for f in s.required_fields()] == ["a"]


def test_validate_required_raises_for_missing_first_field() -> None:
    s = CredentialSchema(
        source="x",
        title="X",
        fields=(
            _f("a", "X_A", "A", "text", True),
            _f("b", "X_B", "B", "text", True),
            _f("c", "X_C", "C", "text", False),
        ),
    )
    with pytest.raises(CredentialValidationError) as ei:
        s.validate_required({"a": None, "b": "set"})
    assert ei.value.source == "x"
    assert ei.value.field == "a"


def test_validate_required_passes_when_all_set() -> None:
    s = CredentialSchema(
        source="x",
        title="X",
        fields=(
            _f("a", "X_A", "A", "text", True),
            _f("b", "X_B", "B", "text", False),
        ),
    )
    s.validate_required({"a": "v", "b": None})


def test_validate_required_treats_empty_string_as_missing() -> None:
    s = CredentialSchema(
        source="x",
        title="X",
        fields=(_f("a", "X_A", "A", "text", True),),
    )
    with pytest.raises(CredentialValidationError) as ei:
        s.validate_required({"a": ""})
    assert ei.value.field == "a"


def test_field_rejects_positional_args() -> None:
    with pytest.raises(TypeError):
        CredentialField("k", "e", "l", "text", True)  # type: ignore[misc]
