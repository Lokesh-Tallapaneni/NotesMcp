"""Message ids use the shared monotonic ULID generator in ``core/ulid.py``."""

from notesmcp.core.ulid import new_ulid

__all__ = ["new_ulid"]
