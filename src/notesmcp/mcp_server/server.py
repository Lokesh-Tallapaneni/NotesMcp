from __future__ import annotations

import logging

from veloce import Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService
from notesmcp.registry import mount_all
from notesmcp.web.errors import register_error_handlers

WriteService = ItemService | AggregatorService

logger = logging.getLogger(__name__)


def build_mcp_app(service: WriteService) -> Veloce:
    """Build the Veloce app exposing every registered MCP tool.

    All operations flow through ``mount_all``, which registers each
    ``@operation`` as a route and/or MCP tool. The same error handlers the
    web app uses translate domain errors into ``isError: true`` MCP results.
    """
    app = Veloce(title="notesmcp")
    # Wake registry for agent_recv waiters — single instance shared across
    # concurrent stdio tool calls. Stdio is one client at a time but each
    # client may still issue concurrent tool calls; the registry keeps the
    # wake event semantics correct.
    from notesmcp.agents.mcp_instructions import apply as _apply_mcp_instructions
    from notesmcp.agents.wake_registry import WakeRegistry as _WakeRegistry

    app.state.wake_registry = _WakeRegistry()
    _apply_mcp_instructions()
    register_error_handlers(app)
    mount_all(app, service)
    return app


# The `notesmcp` console-script entry point moved to
# ``notesmcp.entrypoint:main`` so one binary can dispatch to either the
# stdio subprocess (default) or the web app (--web). This module keeps
# ``build_mcp_app`` — tests import it directly to spin up the MCP app
# without needing the full uvicorn lifecycle.
#
# ``main`` is re-exported so a stale installed console-script entry point
# (that still points at ``notesmcp.mcp_server.server:main``) keeps working
# across the switchover. Runs the stdio subprocess just like it always did.


def main() -> None:
    from notesmcp.entrypoint import main as _main

    _main()


if __name__ == "__main__":  # `python -m notesmcp.mcp_server.server` still works
    main()
