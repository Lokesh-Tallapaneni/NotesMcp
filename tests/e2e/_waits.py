"""Waiting on something only the server knows, from a browser test."""

from __future__ import annotations

import time
from typing import Any


def wait_for_fetched(page: Any, predicate: str, arg: Any = None, timeout_s: float = 10.0) -> None:
    """Wait until the async JS ``predicate`` (given ``arg``) resolves truthy.

    ``page.wait_for_function`` takes a returned Promise as a truthy value and returns at once, so an
    async predicate there checks nothing; ``page.evaluate`` awaits it, so this polls with that.
    """
    deadline = time.monotonic() + timeout_s
    while not page.evaluate(predicate, arg):
        if time.monotonic() > deadline:
            raise AssertionError(f"not true after {timeout_s} s: {predicate}")
        page.wait_for_timeout(100)


def wait_for_held(page: Any, held: list[Any], n: int = 1, timeout_s: float = 10.0) -> None:
    """Wait until a ``page.route`` handler has held ``n`` requests in ``held``.

    The page keeps running between checks (``page.wait_for_timeout``), so the routed request can
    arrive; a request that never comes fails the test here instead of hanging it.
    """
    deadline = time.monotonic() + timeout_s
    while len(held) < n:
        if time.monotonic() > deadline:
            raise AssertionError(f"{len(held)} of {n} held requests after {timeout_s} s")
        page.wait_for_timeout(50)
