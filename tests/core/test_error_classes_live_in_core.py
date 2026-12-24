"""Every error the API can answer with is defined in core/errors.py (S2-02).

Clients switch on ``code``; a class defined in a service is invisible to anyone checking for an
existing one, and two services had already given one condition (a source with no credentials)
two codes and two statuses.
"""

from __future__ import annotations

import ast
from pathlib import Path

import notesmcp

SRC = Path(notesmcp.__file__).parent
CORE = SRC / "core" / "errors.py"
# The security gates keep their own (they answer before a route runs), and two adapter-internal
# errors never leave their provider.
ALLOWED = {
    "security/errors.py",
    "security/scope.py",
    "adapters/http_base.py:RateLimitedError",
    "sources/todoist/client.py:SyncTokenRejected",
}


def _error_names() -> set[str]:
    names = {"NotesMCPError"}
    tree = ast.parse(CORE.read_text(encoding="utf-8"))
    for n in tree.body:
        if isinstance(n, ast.ClassDef):
            names.add(n.name)
    return names


def test_error_classes_are_defined_in_core_errors() -> None:
    core = _error_names()
    offenders = []
    for f in sorted(SRC.rglob("*.py")):
        if f == CORE:
            continue
        rel = f.relative_to(SRC).as_posix()
        for n in ast.parse(f.read_text(encoding="utf-8")).body:
            if not isinstance(n, ast.ClassDef):
                continue
            bases = {ast.unparse(b).split(".")[-1] for b in n.bases}
            if bases & core and rel not in ALLOWED and f"{rel}:{n.name}" not in ALLOWED:
                offenders.append(f"{rel}:{n.name}")
    assert offenders == []
