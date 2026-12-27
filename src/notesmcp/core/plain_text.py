"""A Markdown message as the one plain line a list shows of it."""

from __future__ import annotations

import re
from collections.abc import Iterator

from markdown_it import MarkdownIt
from markdown_it.token import Token

__all__ = ["first_plain_line", "plain_words"]

_PARSER = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
# A list shows one line, so the start of a long message is enough to find it.
_READ_CHARS = 1_000
_WIKILINK = re.compile(r"!?\[\[([^\[\]|\n]+)(?:\|([^\[\]\n]+))?\]\]")
_TASK_BOX = re.compile(r"^\[[ xX]\]\s+")


def first_plain_line(body: str) -> str:
    """The first line of ``body`` with something to read, without its Markdown marks.

    A heading, list item or quote gives its words, a table its first row, a code block its first
    line; a message of marks alone gives its first line as written.
    """
    for line in _lines(_PARSER.parse(body[:_READ_CHARS])):
        if text := " ".join(line.split()):
            return text
    return next((line.strip() for line in body.splitlines() if line.strip()), "")


def plain_words(text: str) -> str:
    """All of a short piece of Markdown on one line, without its marks. The caller bounds its
    length: every character is parsed."""
    return " ".join(" ".join(_lines(_PARSER.parse(text))).split())


def _lines(tokens: list[Token]) -> Iterator[str]:
    row: list[str] | None = None
    for token in tokens:
        if token.type in {"fence", "code_block"}:
            yield from token.content.splitlines()
        elif token.type == "tr_open":
            row = []
        elif token.type == "tr_close" and row is not None:
            yield " · ".join(cell for cell in row if cell)
            row = None
        elif token.type == "inline" and row is not None:
            row.append(_words(token))
        elif token.type == "inline":
            yield from _words(token).splitlines()


def _words(token: Token) -> str:
    """The words of one block; a line break stays a line break. Code reads as it is written."""
    parts = []
    for child in token.children or []:
        if child.type in {"softbreak", "hardbreak"}:
            parts.append("\n")
        elif child.type == "text":
            written = child.content if parts else _TASK_BOX.sub("", child.content)
            parts.append(_WIKILINK.sub(lambda m: m.group(2) or m.group(1), written))
        elif child.type in {"code_inline", "image"}:
            parts.append(child.content)
    return "".join(parts)
