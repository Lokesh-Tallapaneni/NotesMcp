"""Unit coverage for the registry decorators."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from notesmcp.registry._state import (
    _reset_for_tests,
    get_operation,
    get_source,
    get_view,
)
from notesmcp.registry.decorators import operation, source_provider, view


@pytest.fixture(autouse=True)
def _isolate_registries() -> Iterator[None]:
    _reset_for_tests()
    yield
    _reset_for_tests()


def test_operation_decorator_returns_original_handler() -> None:
    async def handler() -> int:
        return 42

    decorated = operation(name="answer", description="Return 42.")(handler)
    assert decorated is handler


def test_operation_decorator_auto_derives_path() -> None:
    @operation(name="weekly_review", description="Weekly review.")
    async def weekly_review() -> None:
        return None

    entry = get_operation("weekly_review")
    assert entry is not None
    assert entry.path == "/api/weekly-review"


def test_operation_decorator_respects_explicit_path() -> None:
    @operation(name="custom", description="Custom path tool.", path="/custom-endpoint")
    async def custom() -> None:
        return None

    entry = get_operation("custom")
    assert entry is not None
    assert entry.path == "/custom-endpoint"


def test_operation_decorator_skips_http_when_disabled() -> None:
    @operation(name="mcp_only", description="MCP-only.", expose_as_http=False)
    async def mcp_only() -> None:
        return None

    entry = get_operation("mcp_only")
    assert entry is not None
    assert entry.path is None
    assert entry.expose_as_http is False
    assert entry.expose_as_mcp_tool is True


def test_source_provider_decorator_returns_original_class() -> None:
    @source_provider(name="linear", title="Linear")
    class LinearSource:
        pass

    entry = get_source("linear")
    assert entry is not None
    assert entry.cls is LinearSource
    assert entry.title == "Linear"


def test_view_decorator_returns_original_handler() -> None:
    async def handler() -> None:
        return None

    decorated = view(path="/dashboard", template="dashboard.html")(handler)
    assert decorated is handler

    entry = get_view("/dashboard")
    assert entry is not None
    assert entry.template == "dashboard.html"
    assert entry.methods == ("GET",)
