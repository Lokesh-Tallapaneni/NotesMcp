"""MCP operations and HTTP endpoints registered via the unified registry.

Every module in this package contains one or more ``@operation``-decorated
functions. The registry auto-discovers them at import via
``notesmcp.registry.discovery.discover_all``.

Adding a new operation: create a function in the appropriate area module,
apply the decorator, write tests under ``tests/operations/<area>/``. No edit
to this ``__init__`` is required — discovery walks the package.
"""
