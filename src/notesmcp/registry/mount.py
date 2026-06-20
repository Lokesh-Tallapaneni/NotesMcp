"""Single mount point that wires the registry onto a Veloce app.

Called once from ``web/app.py:create_app`` and ``mcp_server/server.py:_run``.

Wires every ``@operation``-decorated handler in ``notesmcp.operations`` onto
the Veloce app as a route (when ``expose_as_http``) and/or an MCP tool (when
``expose_as_mcp_tool``). Source providers register via ``@source_provider`` in
``notesmcp.sources.*``; ``build_sources`` (in ``aggregator/registry.py``) reads
from the registry — this module only logs how many were discovered.
"""

from __future__ import annotations

import functools
import inspect
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeAlias

from notesmcp.core.errors import AdapterError
from notesmcp.registry import discovery
from notesmcp.registry._state import (
    OperationEntry,
    all_operations,
    all_sources,
    all_views,
)

if TYPE_CHECKING:
    from veloce import Veloce

    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.core.services import ItemService

    WriteService: TypeAlias = AggregatorService | ItemService

logger = logging.getLogger(__name__)


def _build_route_handler(entry: OperationEntry, service: Any) -> Callable[..., Any]:
    """Bind ``service`` to ``entry.handler`` and strip the service param from the signature.

    Veloce derives the route's request schema (and the MCP tool's input schema)
    from the handler's signature. The operation function takes the service as
    its first positional argument; the wrapper hides that arg so the wire
    contract matches the pre-Stage-2 dual-exposed routes exactly.
    """
    handler = entry.handler
    requires_aggregator = entry.requires_aggregator
    name = entry.name
    sig = inspect.signature(handler)
    params = list(sig.parameters.values())
    if not params:
        raise RuntimeError(f"operation {name!r}: handler must take a service as first arg")
    public_sig = sig.replace(parameters=params[1:])

    @functools.wraps(handler)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        svc = service
        if requires_aggregator:
            from notesmcp.aggregator.service import AggregatorService

            if not isinstance(svc, AggregatorService):
                raise AdapterError(
                    backend="multi",
                    message=f"{name} requires multi-source aggregator",
                )
        return await handler(svc, *args, **kwargs)

    wrapper.__signature__ = public_sig  # type: ignore[attr-defined]
    wrapper.__name__ = name
    return wrapper


def mount_all(app: Veloce, service: WriteService) -> None:
    """Mount every registered operation, source provider, and view on ``app``.

    Operations become Veloce routes (when ``expose_as_http=True``) and MCP
    tools (when ``expose_as_mcp_tool=True``). Veloce's existing route-level
    ``expose_as_mcp_tool`` flag handles the dual-exposure: a single
    ``add_route`` call registers both transports, so both go through the
    same error-handler path registered via ``register_error_handlers``.

    Views become Veloce routes with the original handler called directly —
    views own their own template rendering.

    Sources are not mounted here — ``aggregator/registry.py:build_sources``
    consumes the source registry at service-build time.
    """
    discovery.discover_all()
    app.state.service = service

    for entry in all_operations():
        route_handler = _build_route_handler(entry, service)
        if entry.expose_as_http and entry.path is not None:
            for method in entry.methods:
                app.add_route(
                    entry.path,
                    route_handler,
                    methods=[method],
                    expose_as_mcp_tool=entry.expose_as_mcp_tool,
                    mcp_description=entry.description if entry.expose_as_mcp_tool else None,
                )
        elif entry.expose_as_mcp_tool:
            # MCP-only operation: register as a tool without an HTTP route.
            app.mcp_tool(entry.description, name=entry.name)(route_handler)

    for view_entry in all_views():
        for method in view_entry.methods:
            app.add_route(view_entry.path, view_entry.handler, methods=[method])

    logger.info(
        "registry mounted",
        extra={
            "operations": len(all_operations()),
            "sources": len(all_sources()),
            "views": len(all_views()),
        },
    )
