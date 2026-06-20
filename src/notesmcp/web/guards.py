"""Web-layer route guards — narrow the service type or raise typed errors.

These exceptions preserve the pre-extraction wire shape (``code: "not_aggregator"`` at
400, ``code: "unknown_source"`` at 404) via handlers registered in ``web/errors.py``.
They exist as web-layer concerns rather than core errors because the codes and status
codes are transport contracts, not domain failures.
"""

from __future__ import annotations

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService

WriteService = ItemService | AggregatorService


class NotAggregatorError(Exception):
    """Raised when an endpoint requires AggregatorService but got ItemService."""


class UnknownSourceError(Exception):
    """Raised when a route references a source name that is not registered."""


def require_aggregator(svc: WriteService, *, what: str = "endpoint") -> AggregatorService:
    """Return ``svc`` narrowed to ``AggregatorService`` or raise ``NotAggregatorError``.

    ``what`` shapes the error message ("events require aggregator", "webhooks require
    aggregator", etc.) so the surfaced message stays close to the call site's intent.
    """
    if not isinstance(svc, AggregatorService):
        raise NotAggregatorError(f"{what} requires multi-source aggregator")
    return svc


def require_source(agg: AggregatorService, name: str) -> None:
    """Raise ``UnknownSourceError`` if ``name`` is not a registered source."""
    if not agg.has_source(name):
        raise UnknownSourceError(f"no source named {name!r}")


__all__ = [
    "NotAggregatorError",
    "UnknownSourceError",
    "require_aggregator",
    "require_source",
]
