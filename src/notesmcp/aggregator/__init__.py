"""Public surface of the ``aggregator`` package.

Types that live in collaborator modules (``BulkResult`` / ``BulkItemResult`` in
``bulk``, ``MAX_SSE_SUBSCRIBERS`` in
``events``) are re-exported here so external callers can keep importing
them from ``notesmcp.aggregator`` without depending on the internal split.

Deep imports from ``notesmcp.aggregator.provider`` (SourceProvider, SourceCard, SourceStatus,
SyncResult, HealthCheck, WebhookResult) stay legitimate: it is the aggregator's public contract
with sources. Typed errors live in ``notesmcp.core.errors``.
"""

from __future__ import annotations

from notesmcp.aggregator.bulk import BulkItemResult, BulkResult
from notesmcp.aggregator.events import MAX_SSE_SUBSCRIBERS
from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService

__all__ = [
    "MAX_SSE_SUBSCRIBERS",
    "AggregatorService",
    "BulkItemResult",
    "BulkResult",
    "build_sources",
]
