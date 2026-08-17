"""Deprecation shim — the aggregator-layer errors now live in ``core.errors``.

F2b consolidated the exception hierarchy into a single module so ``core``
never has to import outward. Existing importers keep working via this
re-export for one release; new code should import from ``core.errors``
directly.
"""

from __future__ import annotations

from notesmcp.core.errors import RateLimitFloorReached, ReadOnlyError

__all__ = ["RateLimitFloorReached", "ReadOnlyError"]
