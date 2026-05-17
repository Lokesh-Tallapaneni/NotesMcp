import pytest

from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConfigError,
    ConflictError,
    CycleError,
    NotesMCPError,
    NotFoundError,
    ValidationError,
)


def test_all_errors_inherit_base() -> None:
    for exc in (
        NotFoundError,
        ConflictError,
        ValidationError,
        CycleError,
        BlockedByDependenciesError,
        AdapterError,
        ConfigError,
    ):
        assert issubclass(exc, NotesMCPError)


def test_validation_error_carries_field_and_reason() -> None:
    err = ValidationError(field="title", reason="must not be empty")
    assert err.field == "title"
    assert err.reason == "must not be empty"
    assert "title" in str(err)


def test_blocked_by_dependencies_carries_blocker_ids() -> None:
    err = BlockedByDependenciesError(blocker_ids=("01A", "01B"))
    assert err.blocker_ids == ("01A", "01B")


def test_adapter_error_carries_backend() -> None:
    err = AdapterError(backend="sqlite", message="disk full")
    assert err.backend == "sqlite"
    assert "sqlite" in str(err)


def test_cause_chain_preserved() -> None:
    with pytest.raises(NotFoundError) as ctx:
        try:
            raise KeyError("01XYZ")
        except KeyError as e:
            raise NotFoundError("item 01XYZ not found") from e
    assert isinstance(ctx.value.__cause__, KeyError)
