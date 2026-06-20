"""Unit coverage for the registry state singleton."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from notesmcp.registry._state import (
    OperationEntry,
    SourceProviderEntry,
    ViewEntry,
    _reset_for_tests,
    all_operations,
    all_sources,
    all_views,
    get_operation,
    get_source,
    get_view,
    register_operation,
    register_source_provider,
    register_view,
)


@pytest.fixture(autouse=True)
def _isolate_registries() -> Iterator[None]:
    _reset_for_tests()
    yield
    _reset_for_tests()


async def _noop() -> None:
    return None


def _make_op(name: str = "do_thing", **overrides: object) -> OperationEntry:
    defaults: dict[str, object] = {
        "name": name,
        "handler": _noop,
        "path": "/api/do-thing",
        "methods": ("POST",),
        "expose_as_mcp_tool": True,
        "expose_as_http": True,
        "requires_aggregator": False,
        "description": "Do a thing.",
        "tags": (),
    }
    defaults.update(overrides)
    return OperationEntry(**defaults)  # type: ignore[arg-type]


class _DummySource:
    pass


def test_register_operation_round_trips() -> None:
    entry = _make_op(name="weekly_review", description="Weekly review tool.")
    register_operation(entry)

    retrieved = get_operation("weekly_review")
    assert retrieved is entry
    assert retrieved.description == "Weekly review tool."
    assert retrieved.path == "/api/do-thing"


def test_duplicate_operation_name_raises() -> None:
    register_operation(_make_op(name="dup"))
    with pytest.raises(RuntimeError, match="duplicate operation name"):
        register_operation(_make_op(name="dup"))


def test_operation_must_expose_something() -> None:
    entry = _make_op(
        name="orphan",
        expose_as_mcp_tool=False,
        expose_as_http=False,
        path=None,
    )
    with pytest.raises(RuntimeError, match="neither HTTP- nor MCP-exposed"):
        register_operation(entry)


def test_register_source_provider_round_trips() -> None:
    entry = SourceProviderEntry(name="github", cls=_DummySource, title="GitHub")
    register_source_provider(entry)
    assert get_source("github") is entry


def test_duplicate_source_provider_raises() -> None:
    register_source_provider(SourceProviderEntry(name="s", cls=_DummySource, title="S"))
    with pytest.raises(RuntimeError, match="duplicate source provider name"):
        register_source_provider(SourceProviderEntry(name="s", cls=_DummySource, title="S2"))


def test_register_view_round_trips() -> None:
    entry = ViewEntry(path="/dash", handler=_noop, template="dash.html")
    register_view(entry)
    assert get_view("/dash") is entry


def test_duplicate_view_path_raises() -> None:
    register_view(ViewEntry(path="/x", handler=_noop, template="x.html"))
    with pytest.raises(RuntimeError, match="duplicate view path"):
        register_view(ViewEntry(path="/x", handler=_noop, template="x2.html"))


def test_all_operations_returns_tuple() -> None:
    register_operation(_make_op(name="a"))
    register_operation(_make_op(name="b"))

    result = all_operations()
    assert isinstance(result, tuple)
    assert {e.name for e in result} == {"a", "b"}

    # all_sources / all_views also return tuples (immutable snapshots).
    assert isinstance(all_sources(), tuple)
    assert isinstance(all_views(), tuple)
