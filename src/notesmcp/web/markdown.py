"""Server-side markdown renderer with internal-link rewriting and syntax highlighting."""

from __future__ import annotations

import re
from html import escape

from markdown_it import MarkdownIt
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

_INTERNAL = re.compile(r"\[\[(item|project):([0-9A-Z]{26})\]\]")
_FORMATTER = HtmlFormatter()

# Schemes we allow into rendered <a href="…">. javascript:, data:, vbscript:,
# file:, and unknown schemes collapse to an empty string via safe_url() so
# untrusted URLs from upstream provider payloads can't execute in our origin.
_SAFE_SCHEMES: frozenset[str] = frozenset({"http", "https", "mailto"})


def safe_url(url: object) -> str:
    """Return `url` if its scheme is safe, else ''.

    Accepts anything (URL parsing runs on `str(url)`); a relative or
    fragment-only URL survives unchanged; an absolute URL must carry an
    http/https/mailto scheme. Used as a Jinja filter for every href derived
    from a remote provider's payload.
    """
    if url is None:
        return ""
    s = str(url).strip()
    if not s:
        return ""
    # No scheme = relative / fragment / query — safe to pass through.
    if ":" not in s.split("/", 1)[0]:
        return s
    scheme = s.split(":", 1)[0].strip().lower()
    if scheme in _SAFE_SCHEMES:
        return s
    return ""


def _highlight(code: str, lang: str | None, attrs: object = None) -> str:
    """Render a code block with pygments highlighting.

    When a language IS declared, run pygments. When it isn't, DON'T call
    guess_lexer — it's CPU-heavy on large blocks and can loop on
    pathological input. Plain <pre><code> is fine for unlanguaged code.
    """
    if not lang:
        return f"<pre><code>{escape(code)}</code></pre>"
    try:
        lexer = get_lexer_by_name(lang)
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
