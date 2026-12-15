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
