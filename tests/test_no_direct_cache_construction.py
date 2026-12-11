"""The cache is built from the configured database URL, so no code picks a backend by hand."""

from __future__ import annotations

import re
from pathlib import Path

import notesmcp

_SRC = Path(notesmcp.__file__).resolve().parent
_TESTS = Path(__file__).resolve().parent
_DIRECT = re.compile(r"\bUnifiedCache\(\s*path=")
# The one place each side builds a cache from a path: the class itself and the test helper.
_ALLOWED = {_SRC / "cache" / "unified.py", _TESTS / "databases.py"}


def _offenders(root: Path) -> list[str]:
    return sorted(
        str(path.relative_to(root.parent))
        for path in root.rglob("*.py")
        if path not in _ALLOWED and _DIRECT.search(path.read_text(encoding="utf-8"))
    )


def test_the_server_opens_its_cache_from_the_database_url() -> None:
    assert _offenders(_SRC) == []


def test_tests_get_their_cache_from_make_cache() -> None:
    assert _offenders(_TESTS) == []
