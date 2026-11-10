"""Server-side markdown renderer with internal-link rewriting and syntax highlighting."""

from __future__ import annotations

import re
from html import escape

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

from notesmcp.core.errors import ValidationError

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


_TASK_LINE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])(\])")


def _enable_task_checkboxes(tokens: list[Token]) -> None:
    """Make task checkboxes clickable and tag each with its 0-based source line."""
    for index, token in enumerate(tokens):
        if token.type != "list_item_open" or "task-list-item" not in str(token.attrGet("class")):
            continue
        if token.map is None:
            continue
        inline = next((t for t in tokens[index + 1 : index + 4] if t.type == "inline"), None)
        for child in inline.children or [] if inline else []:
            if child.type == "html_inline" and "task-list-item-checkbox" in child.content:
                child.content = child.content.replace(' disabled="disabled"', "").replace(
                    "<input ", f'<input data-task-line="{token.map[0]}" ', 1
                )
                break


def render_markdown(text: str) -> str:
    """Render markdown text to safe HTML with internal-link rewriting."""
    source = _rewrite_internal(text)
    tokens = _MD.parse(source)
    _enable_task_checkboxes(tokens)
    return str(_MD.renderer.render(tokens, _MD.options, {}))


def toggle_task_line(body: str, line: int, checked: bool) -> str:
    """Return ``body`` with the task checkbox on 0-based source ``line`` set to ``checked``."""
    lines = body.split("\n")
    if not 0 <= line < len(lines):
        raise ValidationError(field="line", reason=f"out of range: {line}")
    match = _TASK_LINE.match(lines[line])
    if match is None:
        raise ValidationError(field="line", reason=f"{line} is not a task item; reload the page")
    mark = "x" if checked else " "
    lines[line] = f"{match.group(1)}{mark}{match.group(3)}{lines[line][match.end() :]}"
    return "\n".join(lines)
