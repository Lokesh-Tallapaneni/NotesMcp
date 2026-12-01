"""guard_methods must also guard coroutine methods a class inherits, or moving a method to a base
class would silently remove its scope check."""

from __future__ import annotations

import pytest

from notesmcp.security.scope import Actor, ScopeError, acting_as, guard_methods


class _Base:
    async def moved(self) -> str:
        return "ran"


@guard_methods(needed="write")
class _Guarded(_Base):
    async def own(self) -> str:
        return "ran"


READER = Actor(prefix="nmcp_r", label="reader", scope="read", kind="agent")


async def test_an_own_method_needs_the_scope() -> None:
    with acting_as(READER), pytest.raises(ScopeError):
        await _Guarded().own()


async def test_an_inherited_method_needs_the_scope_too() -> None:
    with acting_as(READER), pytest.raises(ScopeError):
        await _Guarded().moved()


async def test_a_method_is_wrapped_once_when_the_base_is_guarded_as_well() -> None:
    calls: list[str] = []

    async def after(self: object, name: str, *_: object) -> None:
        calls.append(name)

    @guard_methods(needed="write", after=after)
    class Base:
        async def act(self) -> None:
            return None

    @guard_methods(needed="write", after=after)
    class Child(Base):
        pass

    with acting_as(Actor(prefix="nmcp_w", label="w", scope="write", kind="agent")):
        await Child().act()
    assert calls == ["act"]
