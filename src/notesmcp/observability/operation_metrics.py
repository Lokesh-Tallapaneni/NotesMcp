"""Per-operation metrics hook — one Veloce ``add_instrumentation`` callback.

Reproduces the ``MCP_TOOL_CALLS`` / ``MCP_TOOL_DURATION`` metrics + the
``operation`` structured log line that the retired ``@operation`` decorator
used to emit per call. Uses Veloce's native ``add_instrumentation``
contract, which fires on ANY transport a tool call travels over:
- HTTP requests (through the app's HTTP dispatch)
- MCP tool calls over the stdio subprocess
- MCP tool calls over the streamable-HTTP ``/mcp`` endpoint

The hook receives a ``RequestMetrics`` record with route/method/status/
duration and does the counter+histogram+log emission the wrapper used to
do inline. Registered ONCE in ``create_app`` via ``app.add_instrumentation``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from notesmcp.observability import metrics

if TYPE_CHECKING:
    from veloce import RequestMetrics

logger = logging.getLogger(__name__)


def operation_metrics_hook(m: RequestMetrics) -> None:
    """Emit per-operation counters, histogram, and structured log.

    Route templates from HTTP (e.g. ``/api/items``) and tool names from
    MCP (e.g. ``add_item``) both funnel into the ``tool`` label — pick the
    tool name for MCP calls and fall back to the route template for HTTP.
    """
    # For MCP tool calls Veloce sets method="tools/call" and route=tool.name;
    # for HTTP it sets method="GET"/"POST"/... and route=/path/template.
    # Either way `route` is the low-cardinality label we want.
    label = m.route or m.path or "unmatched"
    outcome = "ok" if 200 <= m.status_code < 400 else "error"
    metrics.registry.inc(metrics.MCP_TOOL_CALLS, {"tool": label, "outcome": outcome})
    metrics.registry.observe(metrics.MCP_TOOL_DURATION, m.duration_ms, {"tool": label})
    logger.info(
        "operation",
        extra={
            "operation": label,
            "method": m.method,
            "outcome": outcome,
            "status_code": m.status_code,
            "duration_ms": int(m.duration_ms),
        },
    )


__all__ = ["operation_metrics_hook"]
