"""Veloce ``Depends()`` resolvers for the web layer.

Replaces the ``svc = request.app.state.service`` boilerplate with one default-value parameter:

    async def foo(agg: AggregatorService = Depends(get_aggregator)) -> ...:
        ...

Veloce caches resolved dependencies within a single request, so a handler
that reaches for the aggregator via three different helpers resolves it
once. ``app.dependency_overrides[get_aggregator] = lambda: fake`` swaps a
fake in for tests — no ``app.state.service = …`` monkey-patching needed.

The agent-messaging trio (``get_identity``, ``get_cache_and_wake``,
``get_event_publisher``) is called inline by the agent routes (``web/api/agents.py``,
``agent_chats.py`` and others), whose handlers take ``request:`` directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import StrictBool
from veloce import Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import AdapterError, LocalOnlyError, SignInRequiredError, ValidationError
from notesmcp.security.api_key_middleware import is_loopback_peer
from notesmcp.security.scope import current_actor, require_person, scope_check
from notesmcp.security.trust import request_policy
from notesmcp.web import state as app_state

if TYPE_CHECKING:
    from notesmcp.agents.messaging import EventPublisher
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache.unified import UnifiedCache


def needs_scope(scope: str) -> Any:
    """Route or router dependency: refuse the call unless the key holds at least ``scope``.

    Declared next to the route (``dependencies=[needs_scope("admin")]``) so the check runs before
    the body is parsed and a handler cannot forget it, over REST and MCP alike (since Veloce 0.24
    a route dependency sees the calling key on every MCP call, streamed ones included).
    """

    return Depends(scope_check(scope))


def needs_person(action: str) -> Any:
    """Route dependency: refuse agent keys (``require_person``) before the body is read."""

    def check() -> None:
        require_person(action)

    return Depends(check)


def is_local_caller(request: Request) -> bool:
    """Whether the caller is on this computer (the public listener's callers never are)."""
    return is_loopback_peer(request.client, request.headers, policy=request_policy(request))


def require_local(request: Request, action: str) -> None:
    """Refuse a caller on another device; ``action`` completes "You can ..."."""
    if not is_local_caller(request):
        raise LocalOnlyError(action)


def needs_local(action: str) -> Any:
    """Route dependency form of ``require_local``."""

    def check(request: Request) -> None:
        require_local(request, action)

    return Depends(check)


def needs_sign_in(action: str) -> Any:
    """Route dependency: a signed-in browser or a key, not just a keyless call from this computer.

    For actions that make this computer stop counting as the person (creating an agent), so the
    person is signed in before the dashboard starts asking for it.
    """

    def check(request: Request) -> None:
        signed_in = getattr(request.state, "signed_in", False)
        if not signed_in and getattr(request.state, "api_key_prefix", None) is None:
            raise SignInRequiredError(action)

    return Depends(check)


def get_aggregator(request: Request) -> AggregatorService:
    """Return the app-scoped ``AggregatorService``."""
    return app_state.service(request.app)


# The one spelling a route uses for the service: ``agg: Agg``.
Agg = Annotated[AggregatorService, Depends(get_aggregator)]

# A true/false JSON body field. Veloce (0.25) publishes StrictBool as a boolean and holds a JSON
# body value and an MCP argument to a real true or false, so "yes", "1" and 1 are refused.
# Flag is optional (null reads as the route's default through read_flag); RequiredFlag must be sent.
Flag = StrictBool | None
RequiredFlag = StrictBool


def read_flag(value: bool | None, name: str, default: bool | None = None) -> bool:
    """A ``Flag``'s value: null reads as ``default``, and a flag with no default refuses it."""
    if value is not None:
        return value
    if default is None:
        raise ValidationError(field=name, reason="must be true or false")
    return default


# Only the owner on this computer reads the local inbox; an open-mode "anonymous" has its own.
_UNKEYED_ACTORS = frozenset({"local"})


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

    Raises ``AdapterError`` if the WakeRegistry is missing on ``app.state`` (the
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
    "Agg",
    "Flag",
    "get_aggregator",
    "get_cache_and_wake",
    "get_event_publisher",
    "get_identity",
    "needs_scope",
    "read_flag",
]
