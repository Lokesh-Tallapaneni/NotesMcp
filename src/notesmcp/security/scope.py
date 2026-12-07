"""Who is making this call, and what they may do.

The API-key gate sets the acting ``Actor`` for the duration of a request (a contextvar, so it
follows the call into the service layer whichever transport carried it: REST, MCP over HTTP, SSE),
and settles it for the whole request so a streamed answer that runs after the gate keeps it.
Service code asks ``require_scope`` before mutating and records the actor on every change. Calls
with no actor (background sync, tests, in-process use) are trusted.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, ClassVar, Final, Literal, TypeVar

from notesmcp.core.errors import NotesMCPError

__all__ = [
    "KINDS",
    "SCOPES",
    "Actor",
    "ScopeError",
    "acting_as",
    "bind_request_id",
    "call_actor_scope",
    "current_actor",
    "current_request_id",
    "guard_methods",
    "is_agent",
    "require_scope",
    "requires_scope",
    "settle_call_actor",
    "with_request_id",
]

Scope = Literal["read", "write", "admin"]
SCOPES: Final[tuple[str, ...]] = ("read", "write", "admin")
_RANK: Final[dict[str, int]] = {name: i for i, name in enumerate(SCOPES)}
# Who holds a key: an AI tool (its changes wait for review) or the owner on another device.
KINDS: Final[tuple[str, ...]] = ("agent", "person")


class ScopeError(NotesMCPError):
    """The API key in use is not allowed to do this."""

    code: ClassVar[str] = "insufficient_scope"
    status: ClassVar[int] = 403

    def __init__(self, *, needed: str, actual: str, actor: Actor | None = None) -> None:
        self.needed = needed
        self.actual = actual
        self.actor = actor
        self.logged = False  # set once the refusal has been written to the change log
        super().__init__(f"this key has scope '{actual}' but the operation needs '{needed}'")

    def details(self) -> dict[str, Any]:
        return {"needed": self.needed, "actual": self.actual}


@dataclass(frozen=True, slots=True)
class Actor:
    """The caller of the current request."""

    prefix: str
    label: str
    scope: str
    request_id: str | None = None
    kind: str = "agent"


class _CallActor:
    """The caller one HTTP request settled on, held for the whole request.

    The gate binds its actor only while the route runs; a streamed answer (an MCP call asking for
    progress, say) runs its tool after that, so it reads the caller from here instead.
    """

    __slots__ = ("actor",)

    def __init__(self) -> None:
        self.actor: Actor | None = None


_ACTOR: ContextVar[Actor | None] = ContextVar("notesmcp_actor", default=None)
# True inside acting_as: an explicit None (the server itself) is not replaced by the call actor.
_ACTOR_BOUND: ContextVar[bool] = ContextVar("notesmcp_actor_bound", default=False)
_CALL_ACTOR: ContextVar[_CallActor | None] = ContextVar("notesmcp_call_actor", default=None)
# The call a change belongs to: set by each transport's entry point and by the background loop.
_REQUEST_ID: ContextVar[str | None] = ContextVar("notesmcp_request_id", default=None)


def current_actor() -> Actor | None:
    if _ACTOR_BOUND.get():
        return _ACTOR.get()
    call = _CALL_ACTOR.get()
    return call.actor if call is not None else None


@contextmanager
def call_actor_scope() -> Iterator[None]:
    """Hold one request's caller for everything that request runs, its streamed body included."""
    token = _CALL_ACTOR.set(_CallActor())
    try:
        yield
    finally:
        _CALL_ACTOR.reset(token)


def settle_call_actor(actor: Actor | None) -> None:
    """Record the caller the gate verified for the rest of this request (no-op outside one)."""
    call = _CALL_ACTOR.get()
    if call is not None:
        call.actor = actor


def is_agent(actor: Actor | None) -> bool:
    """Whether ``actor`` is an AI agent, whose changes are reviewed and held by agent rules.

    No actor means the server itself (background sync, in-process use), never an agent.
    """
    return actor is not None and actor.kind == "agent"


@contextmanager
def acting_as(actor: Actor | None) -> Iterator[None]:
    """Run a block as ``actor`` (used by the gate; handy in tests)."""
    token = _ACTOR.set(actor)
    bound = _ACTOR_BOUND.set(True)
    try:
        yield
    finally:
        _ACTOR_BOUND.reset(bound)
        _ACTOR.reset(token)


def current_request_id() -> str | None:
    """The id of the call in flight (REST, MCP over HTTP or stdio, background sync), if any."""
    return _REQUEST_ID.get()


def bind_request_id(request_id: str | None) -> None:
    """Make ``request_id`` the current call's id until the next call sets its own."""
    _REQUEST_ID.set(request_id)


@contextmanager
def with_request_id(request_id: str | None) -> Iterator[None]:
    """Run a block as one call with ``request_id`` (the background loop, tests)."""
    token = _REQUEST_ID.set(request_id)
    try:
        yield
    finally:
        _REQUEST_ID.reset(token)


def require_scope(needed: str) -> None:
    """Raise ``ScopeError`` if the current actor's scope is below ``needed``."""
    actor = current_actor()
    if actor is not None and _RANK.get(actor.scope, 0) < _RANK[needed]:
        raise ScopeError(needed=needed, actual=actor.scope, actor=actor)


F = TypeVar("F", bound=Callable[..., Awaitable[Any]])


def requires_scope(needed: str) -> Callable[[F], F]:
    """Decorator for a plain async function that needs at least ``needed``."""

    def decorate(fn: F) -> F:
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            require_scope(needed)
            return await fn(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorate


_GUARDED_MARK = "__nm_scope_guarded__"


def _guarded(
    fn: F,
    needed: str,
    after: Callable[..., Awaitable[None]] | None,
    before: Callable[..., Awaitable[Any]] | None = None,
    on_refused: Callable[..., Awaitable[None]] | None = None,
) -> F:
    @functools.wraps(fn)
    async def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            require_scope(needed)
        except ScopeError as refusal:
            if on_refused is not None:
                await on_refused(self, fn.__name__, args, kwargs, refusal)
            raise
        snapshot = await before(self, fn.__name__, args, kwargs) if before is not None else None
        result = await fn(self, *args, **kwargs)
        if after is not None:
            await after(self, fn.__name__, args, kwargs, result, snapshot)
        return result

    setattr(wrapper, _GUARDED_MARK, True)
    return wrapper  # type: ignore[return-value]


def guard_methods(
    *,
    needed: str,
    read_only: frozenset[str] = frozenset(),
    skip: frozenset[str] = frozenset(),
    after: Callable[..., Awaitable[None]] | None = None,
    before: Callable[..., Awaitable[Any]] | None = None,
    on_refused: Callable[..., Awaitable[None]] | None = None,
) -> Callable[[type], type]:
    """Class decorator: every public coroutine method requires ``needed`` unless listed.

    ``read_only`` methods stay open to any scope; ``skip`` methods are left unwrapped (internal
    helpers called from already-authorised methods). ``before`` runs first and its return value
    is handed to ``after``, which runs after a successful call; ``on_refused`` runs when the
    caller's scope is too low, so a refusal can be logged whichever transport carried the call.
    """

    def decorate(cls: type) -> type:
        seen: set[str] = set()
        for klass in cls.__mro__[:-1]:
            for name, fn in list(vars(klass).items()):
                if name in seen:
                    continue
                seen.add(name)
                if name.startswith("_") or name in read_only or name in skip:
                    continue
                # A method already wrapped by a guarded base class is not wrapped a second time.
                if inspect.iscoroutinefunction(fn) and not getattr(fn, _GUARDED_MARK, False):
                    setattr(cls, name, _guarded(fn, needed, after, before, on_refused))
        return cls

    return decorate
