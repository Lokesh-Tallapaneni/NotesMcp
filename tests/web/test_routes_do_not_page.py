"""Paging belongs to the services; a route hands the service's page to its response (S3-03).

Six routes windowed a full list the service returned and four built the page dictionary by hand,
so the cursor fingerprint, the limit and the total were chosen route by route, and a list's
rows were read and sorted whole on every page.
"""

from __future__ import annotations

import ast
from pathlib import Path

import notesmcp

API = Path(notesmcp.__file__).parent / "web" / "api"
PAGING = {"paged_window", "keyset_page", "query_fingerprint", "read_after_cursor"}


def test_no_route_imports_the_paging_helpers() -> None:
    offenders = sorted(
        f"{f.name}: {a.name}"
        for f in API.glob("*.py")
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8")))
        if isinstance(n, ast.ImportFrom) and n.module == "notesmcp.services.pagination"
        for a in n.names
        if a.name in PAGING
    )
    assert offenders == []


def test_no_route_builds_a_page_by_hand() -> None:
    offenders = [
        f"{f.name}:{n}"
        for f in sorted(API.glob("*.py"))
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
        if '"next_cursor": page.next_cursor' in line
    ]
    assert offenders == []
