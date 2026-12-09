"""@mentions in stored text: the neutral token every surface reads, and plain ``@login`` mentions.

A mention is stored as ``@[Display Name](person:<person_id>)``; each source converts it to and from
its own form when it writes or reads. Text inside code spans and fenced blocks is never a mention.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass

from notesmcp.core.errors import ValidationError

TOKEN_RE = re.compile(r"@\[([^\]\n]{1,100})\]\(person:([^)\n]{1,200})\)")
_LOGIN_RE = re.compile(r"(?<![\w.@/-])@([A-Za-z0-9][A-Za-z0-9-]{0,38})(?![\w-])")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[ \t]*$|\Z)", re.M | re.S)
_CODE_SPAN_RE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)", re.S)


@dataclass(frozen=True, slots=True)
class Mention:
    """One token in a text: who it names and where it sits."""

    name: str
    person_id: str
    start: int
    end: int


def _code_spans(text: str) -> list[tuple[int, int]]:
    spans = [m.span() for m in _FENCE_RE.finditer(text)]
    for m in _CODE_SPAN_RE.finditer(text):
        if not any(a <= m.start() < b for a, b in spans):
            spans.append(m.span())
    return spans


def _in_code(pos: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= pos < b for a, b in spans)


def find_mentions(text: str) -> list[Mention]:
    """The tokens in ``text`` outside code, in order."""
    spans = _code_spans(text)
    return [
        Mention(name=m.group(1), person_id=m.group(2), start=m.start(), end=m.end())
        for m in TOKEN_RE.finditer(text)
        if not _in_code(m.start(), spans)
    ]


def find_plain_logins(text: str, logins: Collection[str]) -> set[str]:
    """The listed logins written as ``@login`` outside code, spelled as the list spells them."""
    by_lower = {login.lower(): login for login in logins}
    spans = _code_spans(text)
    found: set[str] = set()
    for m in _LOGIN_RE.finditer(text):
        login = by_lower.get(m.group(1).lower())
        if login is not None and not _in_code(m.start(), spans):
            found.add(login)
    return found


def plain_logins(text: str) -> set[str]:
    """Every ``@login`` written outside code, as written."""
    spans = _code_spans(text)
    return {m.group(1) for m in _LOGIN_RE.finditer(text) if not _in_code(m.start(), spans)}


def mentioned_ids(text: str) -> set[str]:
    """Who a text mentions: token ids and plain ``@login`` names (how some providers write them)."""
    return {m.person_id for m in find_mentions(text)} | plain_logins(text)


def mention_token(name: str, person_id: str) -> str:
    """The stored form of a mention of ``person_id``, shown as ``name``."""
    if not name or "]" in name or "\n" in name or not person_id or set(person_id) & {")", "\n"}:
        raise ValidationError(field="mention", reason=f"cannot mention {name!r} ({person_id!r})")
    return f"@[{name}](person:{person_id})"


def replace_mentions(text: str, render: Callable[[Mention], str]) -> str:
    """``text`` with each token outside code replaced by ``render(mention)``."""
    out: list[str] = []
    last = 0
    for mention in find_mentions(text):
        out.append(text[last : mention.start])
        out.append(render(mention))
        last = mention.end
    out.append(text[last:])
    return "".join(out)


__all__ = [
    "TOKEN_RE",
    "Mention",
    "find_mentions",
    "find_plain_logins",
    "mention_token",
    "mentioned_ids",
    "plain_logins",
    "replace_mentions",
]
