"""A Markdown message as the one plain line a list shows of it."""

from __future__ import annotations

import re
from collections.abc import Iterator

from markdown_it import MarkdownIt
from markdown_it.token import Token

from notesmcp.core.wikilinks import plain_title

__all__ = ["first_plain_line"]

_PARSER = MarkdownIt("commonmark").enable(["table", "strikethrough"])
# A list shows one line, so the start of a long message is enough to find it.
_READ_CHARS = 4_000
_TASK_BOX = re.compile(r"^\[[ xX]\]\s+")


def first_plain_line(body: str) -> str:
    """The first line of ``body`` with something to read, without its Markdown marks.

    A heading, list item or quote gives its words, a table its first row, a code block its first
    line; a message of marks alone gives its first line as written.
    """
    for line in _lines(_PARSER.parse(body[:_READ_CHARS])):
        if text := _TASK_BOX.sub("", plain_title(line)).strip():
            return text
    return next((line.strip() for line in body.splitlines() if line.strip()), "")


def _lines(tokens: list[Token]) -> Iterator[str]:
    row: list[str] | None = None
    for token in tokens:
        if token.type in {"fence", "code_block", "html_block"}:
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
    """The words of one block; a line break stays a line break."""
    parts = []
    for child in token.children or []:
        if child.type in {"softbreak", "hardbreak"}:
            parts.append("\n")
        elif child.type in {"text", "code_inline", "image"}:
            parts.append(child.content)
    return "".join(parts)
