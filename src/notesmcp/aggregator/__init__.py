"""Public surface of the ``aggregator`` package.

Types that live in collaborator modules (``BulkResult`` / ``BulkSkip`` in
``bulk``, ``AgentContext`` in ``views``, ``MAX_SSE_SUBSCRIBERS`` in
``events``) are re-exported here so external callers can keep importing
them from ``notesmcp.aggregator`` without depending on the internal split.

Deep imports from ``notesmcp.aggregator.provider`` (SourceProvider,
SourceCard, SourceStatus, SyncResult, HealthCheck, WebhookResult) and
``notesmcp.aggregator.errors`` (ReadOnlyError, etc.) stay legitimate —
those two modules are the aggregator's PUBLIC contract with source
adapters and typed error surface; deep-importing them is package-level
access, not a private-module leak.
"""

from __future__ import annotations

from notesmcp.aggregator.bulk import BulkResult, BulkSkip
from notesmcp.aggregator.events import MAX_SSE_SUBSCRIBERS
from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.aggregator.views import AgentContext

__all__ = [
    "MAX_SSE_SUBSCRIBERS",
    "AgentContext",
    "AggregatorService",
    "BulkResult",
    "BulkSkip",
    "build_sources",
]
