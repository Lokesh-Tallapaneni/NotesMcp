"""``[[Title]]`` wikilink parsing shared by rendering and backlink recording."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from markdown_it import MarkdownIt

__all__ = [
    "WIKILINK",
    "WIKILINK_ORIGIN",
    "Wikilink",
    "extract_wikilink_titles",
    "normalize_title",
    "parse_wikilink",
    "plain_title",
]

# The origin of a stored link that a body's [[Title]] made.
WIKILINK_ORIGIN: Final = "wikilink"
# [[Title]], [[Title#Heading]] and [[Title|shown text]].
WIKILINK = re.compile(r"\[\[([^\[\]\n|]+?)(?:\|([^\[\]\n]*))?\]\]")
# A heading starts right after its # ("Plan#Scope"), so "C# notes", "Title #12" and "repo#42 fix"
# stay whole titles.
_HEADING = re.compile(r"(?<=\S)#(?=\w)(?!\d+(?:\s|$))")
# [[item:ULID]] / [[project:ULID]] are internal references, not titles.
_INTERNAL_REF = re.compile(r"^(?:item|project):[0-9A-Z]{26}$")
_PARSER = MarkdownIt("commonmark")


_TITLE_WIKILINK = re.compile(r"!?\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
_TITLE_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_TITLE_EMPHASIS = re.compile(r"\*\*|__|~~|`")


def plain_title(title: str) -> str:
    """A title as a row shows it (the web's ``NM.plainTitle``, Android's ``plainTitle``).

    Link and emphasis markup go and the words stay, so ``**Roadmap**`` reads ``Roadmap``.
    """
    text = _TITLE_WIKILINK.sub(lambda m: m.group(2) or m.group(1), title)
    text = _TITLE_EMPHASIS.sub("", _TITLE_LINK.sub(r"\1", text))
    return " ".join(text.split())


def normalize_title(title: str) -> str:
    """Case- and whitespace-insensitive key used to match a wikilink to an item title."""
    return " ".join(title.split()).casefold()


@dataclass(frozen=True, slots=True)
class Wikilink:
    """One ``[[...]]``: the title it names, the heading in it, and the text to show."""

    title: str
    heading: str | None
    shown: str


def parse_wikilink(match: re.Match[str]) -> Wikilink | None:
    """What a ``WIKILINK`` match names; None for an internal reference or an empty title."""
    target = " ".join(match.group(1).split())
    if not target or _INTERNAL_REF.match(target):
        return None
    title, _, heading = _HEADING.sub("\n", target, count=1).partition("\n")
    label = " ".join((match.group(2) or "").split())
    return Wikilink(
        title, heading or None, label or (f"{title} \u203a {heading}" if heading else title)
    )


def extract_wikilink_titles(text: str) -> list[str]:
    """Distinct wikilink titles in ``text`` in first-seen order, ignoring code spans and blocks."""
    seen: dict[str, str] = {}
    for block in _PARSER.parse(text):
        for child in block.children or []:
            if child.type != "text":
                continue
            for match in WIKILINK.finditer(child.content):
                if link := parse_wikilink(match):
                    seen.setdefault(normalize_title(link.title), link.title)
    return list(seen.values())
