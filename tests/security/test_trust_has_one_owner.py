""" "Is this caller local?" is decided in security/trust.py only (S9-05).

It was decided in several places: a loopback-host check in three modules that disagreed on an
empty host, the peer decision in the API-key gate, a sign-in copy importing the gate's private
names, and the two gates importing each other. A fix made in one copy was missed in another,
which is how gate bypasses start.
"""

from __future__ import annotations

import ast
from pathlib import Path

import notesmcp

SRC = Path(notesmcp.__file__).parent
TRUST = SRC / "security" / "trust.py"


def _modules() -> list[tuple[str, ast.Module]]:
    return [
        (f.relative_to(SRC).as_posix(), ast.parse(f.read_text(encoding="utf-8")))
        for f in sorted(SRC.rglob("*.py"))
    ]


def test_only_trust_defines_the_local_caller_checks() -> None:
    owners = {
        f"{rel}:{n.name}"
        for rel, tree in _modules()
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        and n.name in {"is_loopback_host", "is_loopback_peer", "is_loopback_ip", "_is_loopback_ip"}
    }
    assert owners <= {"security/trust.py:is_loopback_host", "security/trust.py:is_loopback_ip"}


def test_no_module_imports_a_private_name_from_the_security_package() -> None:
    offenders = sorted(
        f"{rel}: {n.module}.{a.name}"
        for rel, tree in _modules()
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("notesmcp.security.")
        for a in n.names
        if a.name.startswith("_")
    )
    assert offenders == []


def test_the_api_key_gate_does_not_import_the_dashboard_gate() -> None:
    """middleware imports api_key_middleware; the way back was a cycle hidden in function bodies."""
    tree = ast.parse((SRC / "security" / "api_key_middleware.py").read_text(encoding="utf-8"))
    back = [
        n.lineno
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module == "notesmcp.security.middleware"
    ]
    assert back == []
