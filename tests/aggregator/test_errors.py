from __future__ import annotations

from notesmcp.aggregator.errors import ReadOnlyError
from notesmcp.core.errors import NotesMCPError


def test_read_only_error_subclasses_root() -> None:
    assert issubclass(ReadOnlyError, NotesMCPError)


def test_read_only_error_has_structured_fields() -> None:
    err = ReadOnlyError(source="github", item_id="01ABC")
    assert err.code == "read_only"
    assert err.source == "github"
    assert err.item_id == "01ABC"
    assert "github" in str(err)
    assert "01ABC" in str(err)


def test_read_only_error_re_exported_from_core() -> None:
    from notesmcp.core.errors import ReadOnlyError as Re

    assert Re is ReadOnlyError
