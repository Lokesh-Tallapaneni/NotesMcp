"""Public surface of the ``aggregator`` package.

Types that live in collaborator modules (``BulkResult`` / ``BulkItemResult`` in ``bulk``,
``MAX_SSE_SUBSCRIBERS`` in ``events``, and ``row_ref``, how people quote an item, in ``_row``)
are re-exported here so external callers can keep importing them from ``notesmcp.aggregator``
without depending on the internal split.

The contract with sources (SourceProvider, SyncState, SyncResult, HealthCheck, WebhookResult)
is the provider SDK, ``notesmcp.providers.contract``; ``SourceCard`` is in ``source_card``. Typed
errors live in ``notesmcp.core.errors``.
"""

from __future__ import annotations

from notesmcp.aggregator._row import row_ref
from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.bulk import BulkItemResult, BulkResult
from notesmcp.aggregator.events import MAX_SSE_SUBSCRIBERS
from notesmcp.aggregator.service import AggregatorService

__all__ = [
    "MAX_SSE_SUBSCRIBERS",
    "AggregatorService",
    "BulkItemResult",
    "BulkResult",
    "build_sources",
    "row_ref",
]
