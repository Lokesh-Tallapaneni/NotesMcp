"""One error contract: a domain error's class, its HTTP response and the MCP table agree."""

from __future__ import annotations

from typing import Any

import pytest
from veloce import TestClient, Veloce

from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    NotConfiguredError,
    NotFoundError,
    ReadOnlyError,
    ValidationError,
)
from notesmcp.mcp_surface import ERROR_CODES
from notesmcp.web.errors import register_error_handlers

CASES: list[tuple[Exception, dict[str, Any]]] = [
    (NotFoundError("gone"), {}),
    (ValidationError(field="due", reason="bad"), {"field": "due", "reason": "bad"}),
    (ConflictError("clash"), {}),
    (CycleError("loop"), {}),
    (BlockedByDependenciesError(blocker_ids=("a", "b")), {"blocker_ids": ["a", "b"]}),
    (AdapterError(backend="github", message="down"), {"backend": "github"}),
    (ReadOnlyError(source="github", item_id="i1"), {"source": "github", "item_id": "i1"}),
    (NotConfiguredError("notion"), {"source": "notion"}),
]


def _client(error: Exception) -> TestClient:
    app = Veloce(title="t")
    register_error_handlers(app)

    @app.get("/boom")
    async def boom() -> dict[str, str]:
        raise error

    return TestClient(app)


@pytest.mark.parametrize(("error", "details"), CASES, ids=lambda v: type(v).__name__)
def test_the_http_response_uses_the_codes_on_the_class(
    error: Exception, details: dict[str, Any]
) -> None:
    response = _client(error).get("/boom")
    body = response.json()
    assert response.status_code == type(error).status  # type: ignore[attr-defined]
    assert body["code"] == type(error).code  # type: ignore[attr-defined]
    assert body["details"] == details and body["message"] == str(error)


@pytest.mark.parametrize(("error", "details"), CASES, ids=lambda v: type(v).__name__)
def test_the_mcp_table_lists_every_domain_error_with_the_same_status(
    error: Exception, details: dict[str, Any]
) -> None:
    cls: Any = type(error)
    assert ERROR_CODES[cls.code] == cls.status


def _every_domain_error() -> set[type]:
    import importlib
    import pkgutil

    import notesmcp
    from notesmcp.core.errors import NotesMCPError

    for info in pkgutil.walk_packages(notesmcp.__path__, "notesmcp."):
        importlib.import_module(info.name)
    found: set[type] = set()
    stack = list(NotesMCPError.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls not in found and cls.__module__.startswith("notesmcp."):
            found.add(cls)
            stack.extend(cls.__subclasses__())
    return found


def test_the_mcp_table_lists_every_domain_error_class() -> None:
    from notesmcp.security.errors import SecurityError

    expected = {
        cls.code: cls.status
        for cls in _every_domain_error()
        if not issubclass(cls, SecurityError)  # a page redirect and a bare {"error"} body
    }
    assert {code: ERROR_CODES.get(code) for code in expected} == expected


def test_a_shared_code_always_means_the_same_status() -> None:
    statuses: dict[str, set[int]] = {}
    for cls in _every_domain_error():
        statuses.setdefault(cls.code, set()).add(cls.status)
    assert {code: s for code, s in statuses.items() if len(s) > 1} == {}


def test_codes_are_unique_across_the_table() -> None:
    codes = [type(e).code for e, _ in CASES]  # type: ignore[attr-defined]
    assert len(codes) == len(set(codes))


def test_an_unregistered_error_is_not_dressed_up_as_a_domain_error() -> None:
    app = Veloce(title="t")
    register_error_handlers(app)

    @app.get("/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("unexpected")

    response = TestClient(app).get("/boom")
    assert (response.status_code, response.json()["code"]) == (500, "internal")
    assert "unexpected" not in response.text
