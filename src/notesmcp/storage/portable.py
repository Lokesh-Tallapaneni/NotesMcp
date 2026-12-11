"""SQL text written for SQLite's markers, rewritten for drivers that take ``%s`` / ``%(name)s``."""

from __future__ import annotations

import re
from functools import lru_cache

# Strings, quoted identifiers and comments pass through; the rest is scanned for markers.
_TOKEN = re.compile(
    r"""(?P<skip>'(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n]*|/\*.*?\*/)"""
    r"""|(?P<cast>::)|(?P<named>:[A-Za-z_]\w*)|(?P<positional>\?)|(?P<percent>%)""",
    re.S,
)


@lru_cache(maxsize=4096)
def to_pyformat(sql: str) -> str:
    """``?`` -> ``%s``, ``:name`` -> ``%(name)s``, ``%`` -> ``%%`` outside literals and comments."""
    kinds: set[str] = set()

    def replace(match: re.Match[str]) -> str:
        kind = match.lastgroup
        text = match.group()
        if kind == "positional":
            kinds.add(kind)
            return "%s"
        if kind == "named":
            kinds.add(kind)
            return f"%({text[1:]})s"
        if kind == "percent":
            return "%%"
        if kind == "skip" and text.startswith("'"):
            return text.replace("%", "%%")
        return text

    out = _TOKEN.sub(replace, sql)
    if len(kinds) > 1:
        raise ValueError(f"SQL mixes ? and :name markers: {sql!r}")
    return out


__all__ = ["to_pyformat"]
