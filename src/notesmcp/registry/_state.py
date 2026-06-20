"""Registry state singleton.

Holds three module-level dicts keyed by name (operations, sources, views).
Decorators in ``notesmcp.registry.decorators`` populate them at import time.
Duplicate registration raises ``RuntimeError`` so accidental copy-paste fails
at import, not at the first call site.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from notesmcp.aggregator.provider import SourceProvider

# A handler signature is intentionally untyped here — concrete handlers can be
# either ``async def fn(*args, **kwargs) -> Any`` or class-based. The registry
# stores the reference verbatim; transport adapters in ``mount.py`` validate
# the call shape.
Handler = Callable[..., Any]


@dataclass(frozen=True, slots=True)
class OperationEntry:
    """A registered MCP tool / HTTP endpoint (optionally both).

    Attributes:
        name: MCP tool name. Must be unique across all operations.
        handler: The async function the decorator wrapped.
        path: HTTP path (``/api/...``). ``None`` if ``expose_as_http=False``.
        methods: HTTP methods (typically a single-element tuple).
        expose_as_mcp_tool: Whether to register as an MCP tool.
        expose_as_http: Whether to register as a Veloce route.
        requires_aggregator: ``True`` if the handler needs ``AggregatorService``;
            the mount glue raises ``AdapterError`` against a non-aggregator
            service before invoking the handler.
        description: Used both as the MCP tool description and the OpenAPI
            summary if HTTP-exposed.
        tags: Free-form grouping (used by future docs generators).
    """

    name: str
    handler: Handler
    path: str | None
    methods: tuple[str, ...]
    expose_as_mcp_tool: bool
    expose_as_http: bool
    requires_aggregator: bool
    description: str
    tags: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SourceProviderEntry:
    """A registered source provider class.

    Attributes:
        name: Source name used as the registry key (``"github"``, ``"local"``...).
        cls: The class. Must structurally implement ``SourceProvider``.
        title: User-facing label rendered on the ``/settings`` card.
    """

    name: str
    cls: type[SourceProvider]
    title: str


@dataclass(frozen=True, slots=True)
class ViewEntry:
    """A registered template-rendering web view.

    Views differ from operations in two ways: they return rendered HTML keyed
    to a Jinja template (not JSON), and they are never exposed as MCP tools.

    Attributes:
        path: URL path.
        handler: The view function. Returns a ``TemplateResponse``.
        template: Template path relative to ``web/templates/``.
        methods: HTTP methods, default ``("GET",)``.
        tags: Free-form grouping.
    """

    path: str
    handler: Handler
    template: str
    methods: tuple[str, ...] = ("GET",)
    tags: tuple[str, ...] = ()


_operations: dict[str, OperationEntry] = {}
_sources: dict[str, SourceProviderEntry] = {}
_views: dict[str, ViewEntry] = {}


def register_operation(entry: OperationEntry) -> None:
    if entry.name in _operations:
        raise RuntimeError(f"duplicate operation name: {entry.name!r}")
    if not entry.expose_as_mcp_tool and not entry.expose_as_http:
        raise RuntimeError(
            f"operation {entry.name!r} is neither HTTP- nor MCP-exposed; remove the decorator"
        )
    _operations[entry.name] = entry


def register_source_provider(entry: SourceProviderEntry) -> None:
    if entry.name in _sources:
        raise RuntimeError(f"duplicate source provider name: {entry.name!r}")
    _sources[entry.name] = entry


def register_view(entry: ViewEntry) -> None:
    if entry.path in _views:
        raise RuntimeError(f"duplicate view path: {entry.path!r}")
    _views[entry.path] = entry


def all_operations() -> tuple[OperationEntry, ...]:
    return tuple(_operations.values())


def all_sources() -> tuple[SourceProviderEntry, ...]:
    return tuple(_sources.values())


def all_views() -> tuple[ViewEntry, ...]:
    return tuple(_views.values())


def get_operation(name: str) -> OperationEntry | None:
    return _operations.get(name)


def get_source(name: str) -> SourceProviderEntry | None:
    return _sources.get(name)


def get_view(path: str) -> ViewEntry | None:
    return _views.get(path)


# Test-only: clear the registries between tests that need isolation.
#
# Operation/source/view modules register at import time. After a reset, those
# modules are still cached in ``sys.modules`` so re-importing them does NOT
# re-fire the decorators. Drop the cached modules so a subsequent
# ``discovery.discover_all()`` re-executes the module bodies and repopulates
# the registries.
def _reset_for_tests() -> None:
    import sys

    _operations.clear()
    _sources.clear()
    _views.clear()
    for mod_name in list(sys.modules):
        if mod_name.startswith(("notesmcp.operations", "notesmcp.sources", "notesmcp.views")):
            del sys.modules[mod_name]
