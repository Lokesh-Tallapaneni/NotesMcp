"""Server-side markdown renderer with internal-link rewriting and syntax highlighting."""

from __future__ import annotations

import re
from html import escape

from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, guess_lexer
from pygments.util import ClassNotFound

_INTERNAL = re.compile(r"\[\[(item|project):([0-9A-Z]{26})\]\]")
_FORMATTER = HtmlFormatter()


def _highlight(code: str, lang: str | None, attrs: object = None) -> str:
    try:
        lexer = get_lexer_by_name(lang) if lang else guess_lexer(code)
    except ClassNotFound:
        return f"<pre><code>{escape(code)}</code></pre>"
    return str(highlight(code, lexer, _FORMATTER))


def _make_md() -> MarkdownIt:
    md = MarkdownIt(
        "commonmark",
        {"html": False, "linkify": True, "typographer": True, "highlight": _highlight},
    )
    md.enable("table")
    md.use(tasklists_plugin)
    return md


_MD = _make_md()


def _rewrite_internal(text: str) -> str:
    def sub(m: re.Match[str]) -> str:
        kind, ulid = m.group(1), m.group(2)
        return f"[{kind} {ulid[:6]}…](/{kind}/{ulid})"

    return _INTERNAL.sub(sub, text)


def render_markdown(text: str) -> str:
    """Render markdown text to safe HTML with internal-link rewriting."""
    return str(_MD.render(_rewrite_internal(text)))
