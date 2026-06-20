"""Decorators that register operations, source providers, and views.

Each decorator is a thin facade over ``_state.register_*``. The decorator
returns the original symbol unchanged so direct invocation in tests is
unaffected.

Importing this module has no side effects beyond exposing the decorator
functions; registration fires when a *user* of the decorator is itself imported.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from notesmcp.registry._state import (
    OperationEntry,
    SourceProviderEntry,
    ViewEntry,
    register_operation,
    register_source_provider,
    register_view,
)

F = TypeVar("F", bound=Callable[..., object])
C = TypeVar("C", bound=type)


def operation(
    *,
    name: str,
    description: str,
    path: str | None = None,
    methods: tuple[str, ...] = ("POST",),
    expose_as_mcp_tool: bool = True,
    expose_as_http: bool = True,
    requires_aggregator: bool = False,
    tags: tuple[str, ...] = (),
) -> Callable[[F], F]:
    """Register a function as an MCP tool and (optionally) an HTTP endpoint.

    The handler's type-annotated signature is the contract: it drives both the
    MCP schema (auto-derived by Veloce) and the HTTP request parsing.

    Args:
        name: Unique MCP tool name. Also used to derive the default HTTP path
            (``/api/{name.replace('_', '-')}``) when ``path`` is omitted.
        description: One-line description shown to LLMs as the MCP tool prompt
            and used as the OpenAPI summary.
        path: HTTP path. Auto-derived from ``name`` when not given.
        methods: HTTP methods.
        expose_as_mcp_tool: Register as an MCP tool.
        expose_as_http: Register as an HTTP route.
        requires_aggregator: True if the handler needs ``AggregatorService``
            specifically; the mount glue refuses with ``AdapterError`` on a
            non-aggregator service.
        tags: Free-form grouping.

    Returns:
        The original handler, unchanged.

    Raises:
        RuntimeError: at import time if the operation name is a duplicate, or
            if both ``expose_as_mcp_tool`` and ``expose_as_http`` are False.
    """

    def decorator(handler: F) -> F:
        final_path: str | None = None
        if expose_as_http:
            final_path = path if path is not None else f"/api/{name.replace('_', '-')}"
        register_operation(
            OperationEntry(
                name=name,
                handler=handler,
                path=final_path,
                methods=methods,
                expose_as_mcp_tool=expose_as_mcp_tool,
                expose_as_http=expose_as_http,
                requires_aggregator=requires_aggregator,
                description=description,
                tags=tags,
            )
        )
        return handler

    return decorator


def source_provider(*, name: str, title: str) -> Callable[[C], C]:
    """Register a class as a source provider.

    The class MUST structurally implement the ``SourceProvider`` Protocol from
    ``notesmcp.aggregator.provider``. mypy ``--strict`` enforces this at type-
    check time; the conformance test enforces the runtime contracts (class-level
    ``CREDENTIAL_SCHEMA``, ``from_credentials`` classmethod, ``close()`` if the
    source holds an httpx client).

    Args:
        name: Source registry key (``"github"``, ``"linear"``, ...).
        title: User-facing label rendered on the ``/settings`` card.
    """

    def decorator(cls: C) -> C:
        register_source_provider(SourceProviderEntry(name=name, cls=cls, title=title))
        return cls

    return decorator


def view(
    *,
    path: str,
    template: str,
    methods: tuple[str, ...] = ("GET",),
    tags: tuple[str, ...] = (),
) -> Callable[[F], F]:
    """Register a function as a template-rendering web view.

    Views render HTML keyed to a Jinja template. They are never MCP-exposed —
    use ``@operation`` for any endpoint that should also be callable by an LLM.

    Args:
        path: URL path.
        template: Template path relative to ``web/templates/``.
        methods: HTTP methods. Default ``("GET",)``.
        tags: Free-form grouping.
    """

    def decorator(handler: F) -> F:
        register_view(
            ViewEntry(path=path, handler=handler, template=template, methods=methods, tags=tags)
        )
        return handler

    return decorator
