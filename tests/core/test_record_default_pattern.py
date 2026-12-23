"""A field's default is checked against its pattern by the same linear-time engine as records.

Python's backtracking re took about four times longer for every two characters of
`(a+)+$` against `aaa...!`: a schema save with such a pattern and default froze the
single-process server for hours (S9-02).
"""

from __future__ import annotations

import subprocess
import sys

_CHECK = """
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef, check_schema
evil = FieldDef("code", FieldKind.TEXT, pattern="(a+)+$", default="a" * {n} + "!")
errors = check_schema(RecordTypeDef(name="Probe", purpose="p", fields=(evil,)))
print([e.rule for e in errors])
"""


def test_a_catastrophic_pattern_with_its_default_is_judged_at_once() -> None:
    # In a child process: re holds the GIL in C, so nothing in this one could interrupt it.
    done = subprocess.run(
        [sys.executable, "-c", _CHECK.format(n=40)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-500:]
    # It does not match (the "!" ends the text), so the default is refused, not hung on.
    assert "default" in done.stdout


def test_a_default_that_matches_its_pattern_is_kept() -> None:
    from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef, check_schema

    ok = FieldDef("code", FieldKind.TEXT, pattern="^[A-Z]{3}$", default="EUR")
    bad = FieldDef("other", FieldKind.TEXT, pattern="^[A-Z]{3}$", default="euro")
    errors = check_schema(RecordTypeDef(name="Probe", purpose="p", fields=(ok, bad)))
    assert [e.path for e in errors] == ["other"]
