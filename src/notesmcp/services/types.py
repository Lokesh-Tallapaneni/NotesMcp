"""Types shared by the services and the web layer."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from notesmcp.core.services import ItemService

WriteService = ItemService | AggregatorService

__all__ = ["WriteService"]
