"""Waiting for work that runs side by side."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Iterable
from typing import TypeVar

T = TypeVar("T")


async def gather_to_end(work: Iterable[Awaitable[T]]) -> list[T]:
    """Like ``asyncio.gather``, but it returns or raises only once all of ``work`` has ended.

    A plain ``gather`` that is cancelled, or one of whose parts fails, goes on at the first part
    that ends. At shutdown the others were then still inside a database statement while the
    database closed. The first error, in the order given, is raised.
    """
    ended = await asyncio.gather(*work, return_exceptions=True)
    done: list[T] = []
    for outcome in ended:
        if isinstance(outcome, BaseException):
            raise outcome
        done.append(outcome)
    return done


__all__ = ["gather_to_end"]
