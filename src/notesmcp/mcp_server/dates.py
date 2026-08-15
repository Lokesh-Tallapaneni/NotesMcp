"""Deprecation shim — date parsing now lives in ``core.dates`` (F3).

Business-logic modules were importing from ``notesmcp.mcp_server.dates``,
which meant the entire operations layer could not be imported without
pulling in the MCP transport package. The parsers moved to ``core/dates.py``;
this file re-exports for one release so external importers keep working.
"""

from __future__ import annotations

from notesmcp.core.dates import parse_when, require_when

__all__ = ["parse_when", "require_when"]
