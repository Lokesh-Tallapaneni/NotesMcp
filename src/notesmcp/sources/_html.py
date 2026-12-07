"""Stdlib HTML → markdown converter shared by sources whose upstream stores HTML.

Azure DevOps work-item descriptions are HTML, not markdown. Storing the raw
HTML in the unified ``body`` column meant the web layer's markdown renderer
(``markdown-it`` with ``html: False``) escaped the angle brackets, so users
saw literal ``<div></div>`` in the body. Converting at the ingestion boundary
normalises every source to markdown — every consumer (web, MCP, search) sees
one format.

The converter is intentionally narrow: a single ``HTMLParser`` subclass that
handles the tags real upstream payloads use (paragraphs, line breaks,
formatting, headings, lists, links, images, inline/block code). Unknown tags
fall back to their inner text, which is the right behaviour for things like
``<font>`` or ``<span>`` wrappers Azure occasionally emits.

Two extra hooks are exposed so source adapters can plug in domain logic:

- ``link_resolver`` may rewrite ``<a href>`` URLs (e.g. internal anchor
  cleanups).
- ``image_resolver`` may rewrite ``<img src>`` URLs to point at a
  same-origin proxy that injects the source's credentials. This is how Azure
  attachments — which require a PAT — render as inline images.
"""

from __future__ import annotations

from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import quote

_INLINE_OPEN = {"strong": "**", "b": "**", "em": "*", "i": "*", "code": "`"}
_INLINE_CLOSE = {"strong": "**", "b": "**", "em": "*", "i": "*", "code": "`"}
_BLOCK_TAGS = frozenset(
    {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "pre", "blockquote"}
)
_HEADINGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### ", "h5": "##### ", "h6": "###### "}
# Tags whose content is fully discarded — never reaches the markdown output.
# Includes script/style/head plus the embed-class tags (iframe/object/embed/svg)
# which would either be unsafe to render or leak inner text/attributes
# (e.g. <svg><text>...</text></svg>) into the body when stripped to inner text.
_DROP_CONTENT = frozenset({"script", "style", "head", "iframe", "object", "embed", "svg"})


class _HtmlToMarkdown(HTMLParser):
    def __init__(
        self,
        *,
        link_resolver: Callable[[str], str] | None,
        image_resolver: Callable[[str, str], tuple[str, str]] | None,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self._out: list[str] = []
        self._link_stack: list[str] = []
        self._link_text_starts: list[int] = []
        self._list_stack: list[str] = []  # 'ul' | 'ol'
        self._ol_counter: list[int] = []
        self._in_pre = 0
        self._skip_depth = 0
        self._skip_tag: str | None = None
        # Azure DevOps wraps list-item content in nested <div>/<p>. Treat
        # these as inline while we're inside an <li> so the list prefix
        # doesn't get orphaned from its text by an injected block break.
        self._li_depth = 0
        self._link_resolver = link_resolver
        self._image_resolver = image_resolver

    # --- emit helpers ---------------------------------------------------

    def _emit(self, s: str) -> None:
        if not s:
            return
        self._out.append(s)

    def _emit_block_break(self) -> None:
        if not self._out:
            return
        tail = self._out[-1]
        if tail.endswith("\n\n"):
            return
        if tail.endswith("\n"):
            self._out.append("\n")
        else:
            self._out.append("\n\n")

    def _list_prefix(self) -> str:
        if not self._list_stack:
            return ""
        depth = max(0, len(self._list_stack) - 1)
        indent = "  " * depth
        if self._list_stack[-1] == "ol":
            n = self._ol_counter[-1]
            return f"{indent}{n}. "
        return f"{indent}- "

    # --- tag dispatch ---------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip_depth:
            # Only the dropped tag itself nests: void tags inside it never close.
            if tag == self._skip_tag:
                self._skip_depth += 1
            elif self._skip_tag == "head" and tag == "body":
                self._skip_depth = 0
                self._skip_tag = None
            return
        if tag in _DROP_CONTENT:
            self._skip_depth = 1
            self._skip_tag = tag
            return

        if tag in _HEADINGS:
            self._emit_block_break()
            self._emit(_HEADINGS[tag])
            return

        if tag in ("p", "div"):
            # Suppress block break inside a list item — keeps `1. text` glued
            # together instead of splitting into `1.\n\ntext`.
            if self._li_depth == 0:
                self._emit_block_break()
            return

        if tag == "br":
            self._emit("\n")
            return

        if tag in _INLINE_OPEN:
            self._emit(_INLINE_OPEN[tag])
            return

        if tag == "a":
            href = _attr(attrs, "href") or ""
            if self._link_resolver and href:
                href = self._link_resolver(href)
            self._link_stack.append(href if _is_safe_url(href) else "")
            self._link_text_starts.append(len(self._out))
            return

        if tag == "img":
            src = _attr(attrs, "src") or ""
            alt = _attr(attrs, "alt") or ""
            if self._image_resolver and src:
                src, alt = self._image_resolver(src, alt)
            if src and _is_safe_url(src):
                self._emit(f"![{_escape_text(' '.join(alt.split()))}]({_encode_url(src)})")
            return

        if tag == "ul":
            self._emit_block_break()
            self._list_stack.append("ul")
            return

        if tag == "ol":
            self._emit_block_break()
            self._list_stack.append("ol")
            self._ol_counter.append(1)
            return

        if tag == "li":
            self._emit_block_break()
            self._emit(self._list_prefix())
            self._li_depth += 1
            return

        if tag == "pre":
            self._emit_block_break()
            self._emit("```\n")
            self._in_pre += 1
            return

        if tag == "blockquote":
            self._emit_block_break()
            self._emit("> ")
            return

        # Unknown tag: pass content through, drop the wrapper.

    def handle_endtag(self, tag: str) -> None:
        if self._skip_depth:
            if tag == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skip_tag = None
            return

        if tag in _HEADINGS:
            self._emit("\n")
            return

        if tag in ("p", "div"):
            if self._li_depth == 0:
                self._emit_block_break()
            return

        if tag in _INLINE_CLOSE:
            self._emit(_INLINE_CLOSE[tag])
            return

        if tag == "a" and self._link_stack:
            href = self._link_stack.pop()
            start = self._link_text_starts.pop() if self._link_text_starts else len(self._out)
            text = "".join(self._out[start:]).strip() or _escape_text(href)
            del self._out[start:]
            if href:
                self._emit(f"[{text}]({_encode_url(href)})")
            else:
                self._emit(text)
            return

        if tag == "ul" and self._list_stack and self._list_stack[-1] == "ul":
            self._list_stack.pop()
            self._emit_block_break()
            return

        if tag == "ol" and self._list_stack and self._list_stack[-1] == "ol":
            self._list_stack.pop()
            if self._ol_counter:
                self._ol_counter.pop()
            self._emit_block_break()
            return

        if tag == "li":
            self._emit("\n")
            self._li_depth = max(0, self._li_depth - 1)
            if self._list_stack and self._list_stack[-1] == "ol" and self._ol_counter:
                self._ol_counter[-1] += 1
            return

        if tag == "pre":
            self._emit("\n```\n")
            self._in_pre = max(0, self._in_pre - 1)
            return

        if tag == "blockquote":
            self._emit_block_break()
            return

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if not data:
            return
        if self._in_pre:
            self._emit(data)
            return
        # Collapse whitespace runs in flow text; HTML treats newlines as spaces.
        collapsed = " ".join(data.split())
        if not collapsed:
            return
        if self._link_stack:
            collapsed = _escape_text(collapsed)
        # Preserve a leading space when joining inline runs.
        if data[:1].isspace() and self._out and not self._out[-1].endswith((" ", "\n")):
            self._emit(" ")
        self._emit(collapsed)
        if data[-1:].isspace():
            self._emit(" ")

    def result(self) -> str:
        text = "".join(self._out)
        # Tidy: collapse 3+ blank lines, strip trailing whitespace per line.
        lines = [line.rstrip() for line in text.split("\n")]
        out: list[str] = []
        blank = 0
        for line in lines:
            if line == "":
                blank += 1
                if blank <= 2:
                    out.append(line)
            else:
                blank = 0
                out.append(line)
        return "\n".join(out).strip()


def _escape_text(text: str) -> str:
    """Backslash-escape the characters that would end a link or image label."""
    return text.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


_SAFE_SCHEMES = frozenset({"http", "https", "mailto"})


def _is_safe_url(url: str) -> bool:
    """A relative URL, or one with an http(s) or mailto scheme (no ``javascript:`` or ``data:``)."""
    head = url.strip().split("/", 1)[0]
    if ":" not in head:
        return True
    return head.split(":", 1)[0].strip().lower() in _SAFE_SCHEMES


def _encode_url(url: str) -> str:
    """Percent-encode what would end a markdown link destination (spaces, parens, angles)."""
    return quote(url, safe=":/?#[]@!$&'*+,;=%~")


def _attr(attrs: list[tuple[str, str | None]], name: str) -> str | None:
    for k, v in attrs:
        if k == name:
            return v
    return None


def html_to_markdown(
    html: str,
    *,
    link_resolver: Callable[[str], str] | None = None,
    image_resolver: Callable[[str, str], tuple[str, str]] | None = None,
) -> str:
    """Convert a fragment of HTML to lightweight markdown.

    Pass ``link_resolver`` / ``image_resolver`` to rewrite hrefs and image
    sources at ingestion time — e.g. to point Azure attachment URLs at the
    web layer's authenticated proxy.
    """
    if not html:
        return ""
    parser = _HtmlToMarkdown(link_resolver=link_resolver, image_resolver=image_resolver)
    parser.feed(html)
    parser.close()
    return parser.result()


__all__ = ["html_to_markdown"]
