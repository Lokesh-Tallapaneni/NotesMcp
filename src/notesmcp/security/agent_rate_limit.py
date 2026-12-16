"""Agent-broadcast budget per sender, checked in the handler so REST and MCP calls share it.

The HTTP rate-limit middleware sees an MCP tool call only as a POST to /mcp, so a per-route
override there would not cover ``broadcast_message``.
"""

from __future__ import annotations

import time

from veloce import TokenBucket
from veloce.ratelimit import RateLimitState

from notesmcp.core.errors import RateLimitedError

# A broadcast writes one message per peer: a burst of BROADCAST_BURST, then one every 10 s.
BROADCAST_BURST = 3
_BROADCAST_RATE = TokenBucket(rate=6, per=60, burst=BROADCAST_BURST)


class BroadcastLimiter:
    """Each sender's broadcast budget, kept in this process (one server per database)."""

    def __init__(self) -> None:
        self._states: dict[str, RateLimitState] = {}

    def check(self, sender: str, *, now: float | None = None) -> None:
        """Spend one broadcast from ``sender``'s budget, or raise RateLimitedError."""
        result, state, _ = _BROADCAST_RATE.evaluate(
            self._states.get(sender), time.monotonic() if now is None else now
        )
        self._states[sender] = state
        if not result.allowed:
            raise RateLimitedError("broadcasts", retry_after=result.retry_after)


__all__ = ["BROADCAST_BURST", "BroadcastLimiter"]
