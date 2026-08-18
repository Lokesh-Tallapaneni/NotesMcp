"""Veloce ``Depends()`` resolvers for the web layer.

Removes the ``svc = request.app.state.service`` + ``require_aggregator(svc,
what=…)`` boilerplate that opens every handler today. Two calls become one
default-value parameter:

    async def foo(agg: AggregatorService = Depends(get_aggregator)) -> ...:
        ...

Veloce caches resolved dependencies within a single request, so a handler
that reaches for the aggregator via three different helpers resolves it
once. ``app.dependency_overrides[get_aggregator] = lambda: fake`` swaps a
fake in for tests — no ``app.state.service = …`` monkey-patching needed.

**Migration status** — introduced 2026-08-18 with two files ported
(bulk.py, tags.py) as the working template. Sweep across the remaining
~85 handlers is tracked in docs/todos-from-scope-audit.md T5.

The agent-messaging trio (``get_identity``, ``get_cache_and_wake``,
``get_event_publisher``) is used by agent_messaging.py inline today —
those handlers still open with ``request:`` and call these as normal
functions; when the T5 sweep gets to that file they become
``Depends()`` params like the rest.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from veloce import Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import AdapterError
from notesmcp.web.guards import NotAggregatorError, WriteService

if TYPE_CHECKING:
    from notesmcp.agents.messaging import EventPublisher
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache.unified import UnifiedCache


def get_service(request: Request) -> WriteService:
    """Return the app-scoped write service (ItemService or AggregatorService)."""
    svc: WriteService = request.app.state.service
    return svc


def get_aggregator(request: Request) -> AggregatorService:
    """Return the AggregatorService or raise NotAggregatorError.

    The message intentionally omits the per-endpoint ``what="…"`` label the
    old ``require_aggregator`` carried — a Depends resolver runs before the
    handler dispatches, so per-endpoint context isn't available at raise
    time. The error handler still turns this into the same
    ``code=not_aggregator`` 400 the boilerplate produced.
    """
    svc: WriteService = request.app.state.service
    if not isinstance(svc, AggregatorService):
        raise NotAggregatorError("endpoint requires multi-source aggregator")
    return svc


def get_identity(request: Request) -> str:
    """Return the calling identity's key prefix, or LOOPBACK_PREFIX for local access.

    The API-key gate stamps ``request.state.api_key_prefix`` on any
    authenticated request; loopback + no-key calls fall through to the
    reserved local prefix so agent-messaging (and any other per-caller
    logic) has one non-null address for the local user.
    """
    from notesmcp.agents.messaging import LOOPBACK_PREFIX

    prefix = getattr(request.state, "api_key_prefix", None)
    return str(prefix) if prefix else LOOPBACK_PREFIX


def get_cache_and_wake(request: Request) -> tuple[UnifiedCache, WakeRegistry]:
    """Return the aggregator's cache + app-scoped WakeRegistry.

    Raises ``NotAggregatorError`` if the app is single-backend and
    ``AdapterError`` if the WakeRegistry is missing on ``app.state`` (the
    entry point must install it — agent messaging can't function without
    it).
    """
    agg = get_aggregator(request)
    wake = getattr(request.app.state, "wake_registry", None)
    if wake is None:
        raise AdapterError(
            backend="agents",
            message="WakeRegistry not initialised on app.state",
        )
    return agg.cache, wake


def get_event_publisher(request: Request) -> EventPublisher:
    """Return the aggregator's ``publish_event`` callable for out-of-process fanout."""
    return get_aggregator(request).publish_event


__all__ = [
    "WriteService",
    "get_aggregator",
    "get_cache_and_wake",
    "get_event_publisher",
    "get_identity",
    "get_service",
]
