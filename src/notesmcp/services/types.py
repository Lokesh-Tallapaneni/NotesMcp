"""Types shared by the services and the web layer."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService

# The one service every route and service works against.
WriteService = AggregatorService

__all__ = ["WriteService"]
