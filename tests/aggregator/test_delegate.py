"""Delegate forwards a service method to a collaborator without changing its signature."""

from __future__ import annotations

import pytest

from notesmcp.aggregator._delegate import Delegate


class _Collab:
    async def add(self, a: int, *, b: int = 1) -> int:
        return a + b


class _Service:
    def __init__(self) -> None:
        self._collab = _Collab()

    add = Delegate("_collab", _Collab.add)


async def test_a_delegate_calls_the_collaborator_with_the_same_arguments() -> None:
    svc = _Service()
    assert await svc.add(2) == 3
    assert await svc.add(2, b=5) == 7


def test_class_access_returns_the_descriptor_itself() -> None:
    assert isinstance(_Service.__dict__["add"], Delegate)
    assert _Service.add is _Service.__dict__["add"]


async def test_a_wrong_argument_fails_loudly_like_a_direct_call() -> None:
    with pytest.raises(TypeError):
        await _Service().add(1, c=2)  # type: ignore[call-arg]


def test_a_missing_collaborator_raises_when_used() -> None:
    svc = _Service()
    del svc._collab
    with pytest.raises(AttributeError):
        _ = svc.add
