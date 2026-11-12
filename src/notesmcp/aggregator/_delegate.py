"""A typed descriptor that forwards a method to one of the service's collaborators."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Concatenate, Generic, ParamSpec, TypeVar, overload

P = ParamSpec("P")
R = TypeVar("R")


class Delegate(Generic[P, R]):
    """Forward ``service.name`` to a collaborator method, keeping its exact signature."""

    def __init__(self, collaborator: str, method: Callable[Concatenate[Any, P], R]) -> None:
        self._collaborator = collaborator
        self._name = method.__name__

    @overload
    def __get__(self, obj: None, owner: type | None = None) -> Delegate[P, R]: ...

    @overload
    def __get__(self, obj: object, owner: type | None = None) -> Callable[P, R]: ...

    def __get__(
        self, obj: object | None, owner: type | None = None
    ) -> Delegate[P, R] | Callable[P, R]:
        if obj is None:
            return self
        bound: Callable[P, R] = getattr(getattr(obj, self._collaborator), self._name)
        return bound
