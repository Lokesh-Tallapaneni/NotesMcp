"""``[[Title]]`` wikilink parsing shared by rendering and backlink recording."""

from __future__ import annotations

import re

from markdown_it import MarkdownIt

__all__ = ["WIKILINK", "extract_wikilink_titles", "normalize_title", "plain_title"]

WIKILINK = re.compile(r"\[\[([^\[\]\n|]+?)\]\]")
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


def extract_wikilink_titles(text: str) -> list[str]:
    """Distinct wikilink titles in ``text`` in first-seen order, ignoring code spans and blocks."""
    seen: dict[str, str] = {}
    for block in _PARSER.parse(text):
        for child in block.children or []:
            if child.type != "text":
                continue
            for match in WIKILINK.finditer(child.content):
                title = " ".join(match.group(1).split())
                if title and not _INTERNAL_REF.match(title):
                    seen.setdefault(normalize_title(title), title)
    return list(seen.values())
