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

The agent-messaging trio (``get_identity``, ``get_cache_and_wake``,
``get_event_publisher``) is called inline by agent_messaging.py, whose handlers take
``request:`` directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from veloce import Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import AdapterError
from notesmcp.security.scope import current_actor, require_scope
from notesmcp.services.guards import NotAggregatorError
from notesmcp.services.types import WriteService
from notesmcp.web import state as app_state

if TYPE_CHECKING:
    from notesmcp.agents.messaging import EventPublisher
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache.unified import UnifiedCache


def needs_scope(scope: str) -> Any:
    """Route or router dependency: refuse the call unless the key holds at least ``scope``.

    Declared next to the route (``dependencies=[needs_scope("admin")]``) so the check runs before
    the body is parsed and a handler cannot forget it. Not for MCP tools: a route with
    dependencies runs its handler over MCP without the calling key, so a tool calls
    ``require_scope`` itself.
    """

    def check() -> None:
        require_scope(scope)

    check.__name__ = f"needs_{scope}_scope"
    return Depends(check)


def get_service(request: Request) -> WriteService:
    """Return the app-scoped write service (ItemService or AggregatorService)."""
    return app_state.service(request.app)


def get_aggregator(request: Request) -> AggregatorService:
    """Return the AggregatorService or raise NotAggregatorError.

    The message intentionally omits the per-endpoint ``what="…"`` label the
    old ``require_aggregator`` carried — a Depends resolver runs before the
    handler dispatches, so per-endpoint context isn't available at raise
    time. The error handler still turns this into the same
    ``code=not_aggregator`` 400 the boilerplate produced.
    """
    svc = app_state.service(request.app)
    if not isinstance(svc, AggregatorService):
        raise NotAggregatorError("endpoint requires multi-source aggregator")
    return svc


_UNKEYED_ACTORS = frozenset({"local", "anonymous"})


def get_identity(request: Request) -> str:
    """Return the calling identity's key prefix, or LOOPBACK_PREFIX for local access.

    The API-key gate stamps ``request.state.api_key_prefix`` on any
    authenticated request; loopback + no-key calls fall through to the
    reserved local prefix so agent-messaging (and any other per-caller
    logic) has one non-null address for the local user.
    """
    from notesmcp.agents.messaging import LOOPBACK_PREFIX

    prefix = getattr(request.state, "api_key_prefix", None)
    if not prefix:
        # The MCP bridge builds a fresh request per tool call, so request.state is empty there;
        # the actor the gate set travels with the task and still names the calling key.
        actor = current_actor()
        if actor is not None and actor.prefix not in _UNKEYED_ACTORS:
            prefix = actor.prefix
    return str(prefix) if prefix else LOOPBACK_PREFIX


def get_cache_and_wake(request: Request) -> tuple[UnifiedCache, WakeRegistry]:
    """Return the aggregator's cache + app-scoped WakeRegistry.

    Raises ``NotAggregatorError`` if the app is single-backend and
    ``AdapterError`` if the WakeRegistry is missing on ``app.state`` (the
    entry point must install it — agent messaging can't function without
    it).
    """
    agg = get_aggregator(request)
    wake = app_state.wake_registry(request.app)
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
    "needs_scope",
]
