"""Who is making this call, and what they may do.

The API-key gate sets the acting ``Actor`` for the duration of a request (a contextvar, so it
follows the call into the service layer whichever transport carried it: REST, MCP over HTTP, SSE;
Veloce 0.24 starts a streamed MCP call inside the gate's block, so it keeps the caller too).
Service code asks ``require_scope`` before mutating and records the actor on every change. Calls
with no actor (background sync, tests, in-process use) are trusted.
"""

from __future__ import annotations

import contextlib
import functools
import inspect
from collections.abc import Awaitable, Callable, Iterable, Iterator
from contextlib import AbstractAsyncContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, ClassVar, Final, Literal, TypeVar

from notesmcp.core.errors import DatabaseBusyError, NotesMCPError, NotFoundError
from notesmcp.core.fence import Fence

__all__ = [
    "KINDS",
    "SCOPES",
    "ActionNotAllowedError",
    "Actor",
    "PersonKeyRequiredError",
    "ScopeError",
    "acting_as",
    "bind_actor",
    "bind_request_id",
    "current_actor",
    "current_request_id",
    "declared_scope",
    "guard_methods",
    "has_scope",
    "is_agent",
    "require_action",
    "require_person",
    "require_project",
    "require_scope",
    "require_unfenced",
    "requires_scope",
    "scope_check",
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


class PersonKeyRequiredError(NotesMCPError):
    """An agent key, of any scope, asked for one of the owner's levers."""

    code: ClassVar[str] = "person_key_required"
    status: ClassVar[int] = 403

    def __init__(self, action: str) -> None:
        self.action = action
        super().__init__(f"an agent key cannot {action}; use a person admin key")

    def details(self) -> dict[str, Any]:
        return {"action": self.action}


class ActionNotAllowedError(NotesMCPError):
    """The key's action list leaves this tool out."""

    code: ClassVar[str] = "action_not_allowed"
    status: ClassVar[int] = 403

    def __init__(self, action: str) -> None:
        self.action = action
        super().__init__(f"this key is not allowed to use {action}")

    def details(self) -> dict[str, Any]:
        return {"action": self.action}


@dataclass(frozen=True, slots=True)
class Actor:
    """The caller of the current request."""

    prefix: str
    label: str
    scope: str
    request_id: str | None = None
    kind: str = "agent"
    # Set for a key fenced to some projects: everything outside them does not exist for it.
    fence: Fence | None = None
    # Set for a key limited to some tools: the tool and route names it may use.
    actions: frozenset[str] | None = None


_ACTOR: ContextVar[Actor | None] = ContextVar("notesmcp_actor", default=None)
# The call a change belongs to: set by each transport's entry point and by the background loop.
_REQUEST_ID: ContextVar[str | None] = ContextVar("notesmcp_request_id", default=None)
# The database ownership epoch this request's API key was checked in; None when none was.
_KEY_EPOCH: ContextVar[int | None] = ContextVar("notesmcp_key_epoch", default=None)


def note_key_checked(epoch: int) -> None:
    """Record that this request's key was checked while the database's ownership epoch was so."""
    _KEY_EPOCH.set(epoch)


def require_key_checked_in(epoch: int) -> None:
    """Refuse a write whose key was checked before the database last changed hands here.

    A server that took its Postgres database back may meet a request authenticated before the
    other server revoked or narrowed the key; checked again, it gets the current answer.
    """
    seen = _KEY_EPOCH.get()
    if seen is not None and seen != epoch:
        raise DatabaseBusyError(
            backend="handoff",
            message="the server changed hands while this request waited; try again",
        )


def current_actor() -> Actor | None:
    return _ACTOR.get()


def is_agent(actor: Actor | None) -> bool:
    """Whether ``actor`` is an AI agent, whose changes are reviewed and held by agent rules.

    No actor means the server itself (background sync, in-process use), never an agent.
    """
    return actor is not None and actor.kind == "agent"


@contextmanager
def acting_as(actor: Actor | None) -> Iterator[None]:
    """Run a block as ``actor`` (used by the gate; handy in tests)."""
    token = _ACTOR.set(actor)
    try:
        yield
    finally:
        _ACTOR.reset(token)


def bind_actor(actor: Actor | None) -> None:
    """Make ``actor`` the caller of the current call (one stdio tool call runs in its own task)."""
    _ACTOR.set(actor)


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


def has_scope(needed: str) -> bool:
    """Whether the current actor's scope reaches ``needed`` (no actor: this server itself)."""
    actor = current_actor()
    return actor is None or _RANK.get(actor.scope, 0) >= _RANK[needed]


def require_scope(needed: str) -> None:
    """Raise ``ScopeError`` if the current actor's scope is below ``needed``."""
    actor = current_actor()
    if actor is not None and not has_scope(needed):
        raise ScopeError(needed=needed, actual=actor.scope, actor=actor)


def require_project(
    project_id: str | None, access: Literal["read", "write"], *, missing: str
) -> None:
    """Refuse a fenced caller outside its projects as if the thing did not exist.

    A project the key may only read refuses a write with ``ScopeError`` instead.

    ``missing`` is the message the caller gives for a thing that is not there, so the two
    answers are the same and a key cannot learn that another project holds an id.
    """
    actor = current_actor()
    if actor is None or actor.fence is None:
        return
    if not actor.fence.can_read(project_id):
        raise NotFoundError(missing)
    if access == "write" and not actor.fence.can_write(project_id):
        # The caller can see it, so saying it is missing would mislead; say what it lacks.
        raise ScopeError(needed="write", actual="read", actor=actor)


def require_unfenced(missing: str) -> None:
    """Refuse a fenced caller a server-wide thing, answering as if it did not exist."""
    actor = current_actor()
    if actor is not None and actor.fence is not None:
        raise NotFoundError(missing)


def require_action(name: str) -> None:
    """Refuse a caller whose key's action list leaves ``name`` out."""
    actor = current_actor()
    if actor is not None and actor.actions is not None and name not in actor.actions:
        raise ActionNotAllowedError(name)


def require_person(action: str) -> None:
    """Refuse an agent caller: its changes wait for review, so it cannot hold the owner's levers.

    ``action`` completes "an agent key cannot ..." in the refusal.
    """
    if is_agent(current_actor()):
        raise PersonKeyRequiredError(action)


_NEEDED_ATTR = "__nm_needed_scope__"


def scope_check(needed: str) -> Callable[[], None]:
    """A check that refuses a key below ``needed``, marked so ``declared_scope`` can find it."""

    def check() -> None:
        require_scope(needed)

    check.__name__ = f"needs_{needed}_scope"
    setattr(check, _NEEDED_ATTR, needed)
    return check


def declared_scope(dependencies: Iterable[Any]) -> str | None:
    """The scope a route declares among its ``Depends`` (``needs_scope``), if any."""
    for dep in dependencies:
        needed = getattr(getattr(dep, "dependency", None), _NEEDED_ATTR, None)
        if isinstance(needed, str):
            return needed
    return None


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
    around: Callable[[Any], AbstractAsyncContextManager[Any]] | None = None,
) -> F:
    @functools.wraps(fn)
    async def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            require_scope(needed)
        except ScopeError as refusal:
            if on_refused is not None:
                await on_refused(self, fn.__name__, args, kwargs, refusal)
            raise
        async with around(self) if around is not None else contextlib.nullcontext():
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
    around: Callable[[Any], AbstractAsyncContextManager[Any]] | None = None,
    outside_around: frozenset[str] = frozenset(),
) -> Callable[[type], type]:
    """Class decorator: every public coroutine method requires ``needed`` unless listed.

    ``read_only`` methods stay open to any scope; ``skip`` methods are left unwrapped (internal
    helpers called from already-authorised methods). ``before`` runs first and its return value
    is handed to ``after``, which runs after a successful call; ``on_refused`` runs when the
    caller's scope is too low, so a refusal can be logged whichever transport carried the call.
    ``around(self)`` is a context the whole call runs in, ``before`` and ``after`` included;
    ``outside_around`` methods keep the scope check but skip it (a read on a write class).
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
                    wrapped = _guarded(
                        fn,
                        needed,
                        after,
                        before,
                        on_refused,
                        None if name in outside_around else around,
                    )
                    setattr(cls, name, wrapped)
        return cls

    return decorate
