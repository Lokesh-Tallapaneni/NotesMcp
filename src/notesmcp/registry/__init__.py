"""In-process operation/source/view registry.

Single-place registration for MCP tools, source providers, and web views.
Decorators in this package register their target at import time; the bootstrap
calls ``mount_all`` exactly once to wire everything into the Veloce app.

Public surface:

- ``@operation`` — register an MCP tool that may also be HTTP-exposed
- ``@source_provider`` — register a source provider class
- ``@view`` — register a template-rendering web view
- ``mount_all`` — wire everything onto a Veloce app at bootstrap time
- ``all_operations`` / ``all_sources`` / ``all_views`` — registry introspection
"""

from notesmcp.registry._state import (
    OperationEntry,
    SourceProviderEntry,
    ViewEntry,
    all_operations,
    all_sources,
    all_views,
    get_operation,
    get_source,
    get_view,
)
from notesmcp.registry.decorators import operation, source_provider, view
from notesmcp.registry.mount import mount_all

__all__ = [
    "OperationEntry",
    "SourceProviderEntry",
    "ViewEntry",
    "all_operations",
    "all_sources",
    "all_views",
    "get_operation",
    "get_source",
    "get_view",
    "mount_all",
    "operation",
    "source_provider",
    "view",
]
