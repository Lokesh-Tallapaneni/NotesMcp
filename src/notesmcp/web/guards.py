"""Web-layer route guards.

The typed errors keep the wire shape (``code: "not_aggregator"`` at 400, ``code:
"unknown_source"`` at 404) through the handlers registered in ``web/errors.py``; the guards
themselves live in ``services.guards`` so services can use them.
"""

from __future__ import annotations

from notesmcp.services.guards import (
    NotAggregatorError,
    UnknownSourceError,
    require_aggregator,
    require_source,
)

__all__ = [
    "NotAggregatorError",
    "UnknownSourceError",
    "require_aggregator",
    "require_source",
]
