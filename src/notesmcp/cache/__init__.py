"""Async SQLite-backed unified cache for the multi-source aggregator."""

from notesmcp.cache._comments import CommentTarget, StoredComment
from notesmcp.cache._project_people import StoredPerson
from notesmcp.cache._types import IdempotencyRecord
from notesmcp.cache.unified import UnifiedCache

__all__ = [
    "CommentTarget",
    "IdempotencyRecord",
    "StoredComment",
    "StoredPerson",
    "UnifiedCache",
]
