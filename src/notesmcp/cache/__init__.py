"""Async SQLite-backed unified cache for the multi-source aggregator."""

from notesmcp.cache._types import IdempotencyRecord
from notesmcp.cache.unified import UnifiedCache

__all__ = ["IdempotencyRecord", "UnifiedCache"]
