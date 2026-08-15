"""Public surface of the ``aggregator`` package.

F23 declares what other layers may depend on. ``operations`` reads through
``AggregatorService``; ``web`` needs the same plus ``MAX_SSE_SUBSCRIBERS``;
transport layers work with the Protocol types (``SourceProvider`` and its
capability subtypes) not the concrete implementations. Everything else in
this package is internal.
"""

from __future__ import annotations

from notesmcp.aggregator.provider import (
    HealthCheck,
    HealthLight,
    LabelableSource,
    SourceCard,
    SourceName,
    SourceProvider,
    SourceStatus,
    SyncOutcome,
    SyncResult,
    WebhookAcceptingSource,
    WebhookResult,
    WritableSource,
)
from notesmcp.aggregator.service import (
    MAX_SSE_SUBSCRIBERS,
    AgentContext,
    AggregatorService,
    BulkResult,
    BulkSkip,
)

__all__ = [
    "MAX_SSE_SUBSCRIBERS",
    "AgentContext",
    "AggregatorService",
    "BulkResult",
    "BulkSkip",
    "HealthCheck",
    "HealthLight",
    "LabelableSource",
    "SourceCard",
    "SourceName",
    "SourceProvider",
    "SourceStatus",
    "SyncOutcome",
    "SyncResult",
    "WebhookAcceptingSource",
    "WebhookResult",
    "WritableSource",
]
