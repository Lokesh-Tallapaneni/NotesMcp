"""No browser test waits on a Promise with wait_for_function: it would pass without checking."""

from __future__ import annotations

import re
from pathlib import Path

_WAIT = re.compile(r"wait_for_function\(\s*((?:\"[^\"]*\"\s*)+)", re.MULTILINE)
_ASYNC = re.compile(r"\basync\b|\bfetch\(|\.then\(")


def test_no_wait_for_function_predicate_returns_a_promise() -> None:
    found = [
        f"{path.name}: {match.group(1)[:80]}"
        for path in sorted(Path(__file__).parent.glob("*.py"))
        for match in _WAIT.finditer(path.read_text(encoding="utf-8"))
        if _ASYNC.search(match.group(1))
    ]
    assert found == [], "use _waits.wait_for_fetched for a predicate that awaits: " + str(found)
