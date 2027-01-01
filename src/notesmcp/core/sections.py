"""A note as the sections its headings make: an outline to choose from, and edits to one part."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal

from markdown_it import MarkdownIt

from notesmcp.core.errors import ValidationError
from notesmcp.core.wikilinks import normalize_title, plain_title

__all__ = ["BodyAction", "Section", "changed_part", "edit_text", "outline", "read_sections"]

BodyAction = Literal["append", "prepend", "replace", "find_replace"]

_PARSER = MarkdownIt("commonmark")
_HEADINGS_NAMED = 20
_LINE_END = re.compile(r"\r\n|\r|\n")
# A list item or a table row: two of them in a row stay one list or table.
_ROW = re.compile(r"\s*(?:[-*+]\s|\d+[.)]\s|\|)")


@dataclass(frozen=True, slots=True)
class Section:
    """One heading with everything under it, its smaller headings included.

    ``start`` and ``end`` are offsets in the body, ``text`` where the words under the heading
    begin. The words before the first heading are a section with an empty heading and level 0.
    """

    heading: str
    level: int
    start: int
    text: int
    end: int

    def wire(self) -> dict[str, Any]:
        return {"heading": self.heading, "level": self.level, "chars": self.end - self.start}


def outline(body: str) -> list[Section]:
    """The sections of ``body`` in order; a ``#`` inside code or a quote is not a heading."""
    offsets = [0, *(m.end() for m in _LINE_END.finditer(body)), len(body)]
    tokens = _PARSER.parse(body)
    found: list[tuple[str, int, int, int]] = []
    for token, inline in pairwise(tokens):
        if token.type != "heading_open" or token.level or token.map is None:
            continue
        first, after = token.map
        heading = plain_title(inline.content)
        found.append((heading, int(token.tag[1]), offsets[first], offsets[after]))
    sections = [
        Section(heading, level, start, text, _end(found[n + 1 :], level, len(body)))
        for n, (heading, level, start, text) in enumerate(found)
    ]
    intro = found[0][2] if found else len(body)
    if body[:intro].strip():
        sections.insert(0, Section("", 0, 0, 0, intro))
    return sections


def _end(later: Sequence[tuple[str, int, int, int]], level: int, length: int) -> int:
    return next((start for _, other, start, _ in later if other <= level), length)


def read_sections(body: str, headings: Sequence[str]) -> str:
    """The named sections of ``body`` in the order they stand, each part once."""
    sections = outline(body)
    wanted = [s for h in headings for s in _named(sections, h)]
    parts: list[str] = []
    reached = 0
    for section in sorted(wanted, key=lambda s: (s.start, -s.end)):
        if section.start >= reached:
            parts.append(body[section.start : section.end].strip("\n"))
            reached = section.end
    return "\n\n".join(parts)


def _named(sections: Sequence[Section], heading: str) -> list[Section]:
    key = normalize_title(plain_title(heading.strip().lstrip("#")))
    found = [s for s in sections if normalize_title(s.heading) == key]
    if not found:
        names = [s.heading for s in sections if s.heading][:_HEADINGS_NAMED]
        raise ValidationError(
            field="section",
            reason=f"no heading {heading!r}; "
            + (f"the note has: {', '.join(names)}" if names else "the note has no headings"),
        )
    return found


def edit_text(
    body: str,
    action: BodyAction,
    text: str,
    *,
    section: str | None = None,
    find: str | None = None,
    replace_all: bool = False,
) -> str:
    """``body`` with one part changed, the rest left exactly as it was."""
    if (find is None) == (action == "find_replace"):
        raise ValidationError(field="find", reason="goes with action=find_replace, and only there")
    start, end = 0, len(body)
    if section is not None:
        named = _named(outline(body), section)
        if len(named) > 1:
            raise ValidationError(
                field="section", reason=f"{len(named)} headings read {section!r}; use find_replace"
            )
        start, end = named[0].text, named[0].end
    part = body[start:end]
    if action == "find_replace":
        return body[:start] + _replaced(part, str(find), text, replace_all) + body[end:]
    kept, new = part.strip("\n"), text.strip("\n")
    if action == "append":
        new = _joined(kept, new)
    elif action == "prepend":
        new = _joined(new, kept)
    before, after = body[:start], body[end:]
    if before and not before.endswith("\n"):
        before += "\n"
    # The blank lines around the part stay as they were.
    above = part[: len(part) - len(part.lstrip("\n"))] if kept else "\n" * bool(before)
    below = part[len(part.rstrip("\n")) :] if kept else ""
    if after:
        below = below or "\n\n"
    return before + above + new + below + after if new else before + after


def changed_part(before: str, after: str, section: str | None, limit: int) -> str:
    """The section an edit changed, as it stands in ``after``: the one the edit named, else the
    smallest that holds the whole change, else the body. ``limit`` characters around the change
    when that is longer."""
    at, end = _changed(before, after)
    sections = outline(after)
    if section is None:
        around = [s for s in sections if s.start <= at and end <= s.end]
    else:
        # An edit leaves everything up to its section's heading as it was.
        start = _named(outline(before), section)[0].start
        around = [s for s in sections if s.start == start]
    low, high = (around[-1].start, around[-1].end) if around else (0, len(after))
    if high - low > limit:
        low = max(low, min(at - limit // 4, high - limit))
        high = low + limit
    part = after[low:high]
    return part if part == after else part.strip("\n")


def _changed(before: str, after: str) -> tuple[int, int]:
    """Where the changed text stands in ``after``, without the line ends around it."""
    at = len(os.path.commonprefix((before, after)))
    tail = len(os.path.commonprefix((before[at:][::-1], after[at:][::-1])))
    end = len(after) - tail
    while at < end and after[at] == "\n":
        at += 1
    while end > at and after[end - 1] == "\n":
        end -= 1
    return at, end


def _joined(first: str, second: str) -> str:
    if not first or not second:
        return first or second
    rows = _ROW.match(first.rsplit("\n", 1)[-1]) and _ROW.match(second)
    return first + ("\n" if rows else "\n\n") + second


def _replaced(part: str, find: str, text: str, replace_all: bool) -> str:
    count = part.count(find) if find else 0
    if not count:
        raise ValidationError(field="find", reason="not in the text; read the note again")
    if count > 1 and not replace_all:
        raise ValidationError(
            field="find", reason=f"stands {count} times; give more of it, or replace_all=true"
        )
    return part.replace(find, text)
