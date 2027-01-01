"""Server-side markdown renderer with internal-link rewriting and syntax highlighting."""

from __future__ import annotations

import asyncio
import re
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from html import escape
from itertools import pairwise
from urllib.parse import quote

from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

from notesmcp.core.errors import ValidationError
from notesmcp.core.mentions import Mention, replace_mentions
from notesmcp.core.paths import attachment_file_url, item_page_url, media_proxy_url
from notesmcp.core.wikilinks import WIKILINK, Wikilink, normalize_title, parse_wikilink

_INTERNAL = re.compile(r"\[\[(item|project):([0-9A-Z]{26})\]\]")
# nowrap: markdown-it supplies the <pre>; the formatter's own <div><pre> would nest inside it.
_FORMATTER = HtmlFormatter(nowrap=True)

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


# Highlighting costs about 5 ms per KB of code: past this a block is shown plain.
_HIGHLIGHT_MAX_CHARS = 20_000
# Past this length a body is rendered on a worker thread, so it cannot stall other requests.
_INLINE_RENDER_MAX_CHARS = 4_000


def _highlight(code: str, lang: str | None, attrs: object = None) -> str:
    """Render a code block with pygments highlighting.

    When a language IS declared, run pygments. When it isn't, DON'T call
    guess_lexer — it's CPU-heavy on large blocks and can loop on
    pathological input. Plain <pre><code> is fine for unlanguaged code,
    and for a block too long to highlight quickly.
    """
    if not lang or len(code) > _HIGHLIGHT_MAX_CHARS:
        return f"<pre><code>{escape(code)}</code></pre>"
    try:
        lexer = get_lexer_by_name(lang)
    except ClassNotFound:
        return f"<pre><code>{escape(code)}</code></pre>"
    body = str(highlight(code, lexer, _FORMATTER))
    return f'<pre class="hl"><code class="language-{escape(lang)}">{body}</code></pre>'


def _is_external(url: str) -> bool:
    lowered = url.strip().lower()
    return lowered.startswith(("http://", "https://", "//"))


def _render_link_open(
    renderer: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType
) -> str:
    """An off-site link opens in a new tab and gets neither our window nor our address."""
    token = tokens[idx]
    href = str(token.attrGet("href") or "")
    attachment = _attachment_url(href)
    if attachment is not None:
        token.attrSet("href", attachment)
        token.attrSet("class", "file-link")
        token.attrSet("target", "_blank")
        token.attrSet("rel", "noopener noreferrer")
    elif _is_external(href):
        token.attrSet("target", "_blank")
        token.attrSet("rel", "noopener noreferrer")
    return renderer.renderToken(tokens, idx, options, env)


_ATTACHMENT_REF = re.compile(r"^attachment:([A-Za-z0-9]{8,40})$")
_PROXIED = ("http://", "https://")


def _attachment_url(ref: str) -> str | None:
    """``attachment:<id>`` as the URL the attachment's bytes are served from."""
    match = _ATTACHMENT_REF.match(ref.strip())
    return attachment_file_url(match.group(1)) if match else None


def _fallback_image(href: str, src: str, alt: str) -> str:
    """A picture inside a link to ``href``; ds.js turns it into a plain link if it cannot load."""
    return (
        f'<a class="remote-image" href="{escape(href)}" target="_blank" '
        f'rel="noopener noreferrer"><img src="{escape(src)}" alt="{escape(alt)}" '
        f'loading="lazy" referrerpolicy="no-referrer"></a>'
    )


def _render_image(
    renderer: RendererHTML, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType
) -> str:
    """Images from this server and attachments show as they are; images from other sites go through
    this server's guarded proxy, so the browser never contacts a third party (the page policy would
    block it anyway). If the proxy refuses, ds.js swaps the picture for a link to the original."""
    token = tokens[idx]
    src = str(token.attrGet("src") or "")
    alt = renderer.renderInlineAsText(token.children or [], options, env)
    attachment = _attachment_url(src)
    if attachment is not None:
        # A deleted or missing file becomes a link, as a remote picture does.
        return _fallback_image(attachment, attachment, alt)
    if src.strip().lower().startswith("attachment:"):
        return f'<span class="ext-image">Image: {escape(alt or src)}</span>'
    token.attrSet("loading", "lazy")
    if src.lower().startswith(_PROXIED):
        return _fallback_image(src, media_proxy_url(src), alt)
    if _is_external(src):
        label = escape(alt or src)
        return (
            f'<a class="ext-image" href="{escape(src)}" target="_blank" '
            f'rel="noopener noreferrer">Image: {label}</a>'
        )
    return renderer.image(tokens, idx, options, env)


def _make_md() -> MarkdownIt:
    md = MarkdownIt(
        "commonmark",
        {"html": False, "linkify": True, "typographer": True, "highlight": _highlight},
    )
    md.enable(["table", "linkify", "strikethrough"])
    md.use(tasklists_plugin)
    md.use(footnote_plugin)
    md.add_render_rule("link_open", _render_link_open)
    md.add_render_rule("image", _render_image)
    return md


_MD = _make_md()


def _internal_link_html(kind: str, ulid: str) -> str:
    page = "item" if kind == "item" else "projects"
    return f'<a href="/{page}/{ulid}">{kind} {ulid[:6]}…</a>'


def _link_internal_refs(tokens: list[Token]) -> None:
    """Turn ``[[item:ULID]]`` in text into links; code and existing link text are left alone."""
    _link_matches(tokens, _INTERNAL, lambda m: _internal_link_html(m.group(1), m.group(2)))


# "#123" as a word of its own: not inside a URL fragment, an HTML entity or a longer word.
ITEM_NUMBER = re.compile(r"(?<![\w&#/])#(\d{1,9})\b")


def item_numbers_in(text: str) -> list[int]:
    """The item numbers a body quotes (#123), to look up before rendering it."""
    return sorted({int(m.group(1)) for m in ITEM_NUMBER.finditer(text)})


def _link_item_numbers(tokens: list[Token], numbers: Mapping[int, str]) -> None:
    """Turn ``#123`` into a link to that item; a number no item has (a colour, say) stays text."""

    def link(match: re.Match[str]) -> str | None:
        item_id = numbers.get(int(match.group(1)))
        if item_id is None:
            return None
        href = escape(item_page_url(item_id))
        return f'<a class="item-ref-link" href="{href}">#{match.group(1)}</a>'

    _link_matches(tokens, ITEM_NUMBER, link)


def _split_text(
    content: str, pattern: re.Pattern[str], html_for: Callable[[re.Match[str]], str | None]
) -> list[Token]:
    """``content`` as text tokens with each match swapped for ``html_for(match)`` (None keeps
    the match as text)."""
    out: list[Token] = []
    pos = 0
    for match in pattern.finditer(content):
        html = html_for(match)
        if html is None:
            continue
        if match.start() > pos:
            plain = Token("text", "", 0)
            plain.content = content[pos : match.start()]
            out.append(plain)
        swapped = Token("html_inline", "", 0)
        swapped.content = html
        out.append(swapped)
        pos = match.end()
    if pos < len(content):
        tail = Token("text", "", 0)
        tail.content = content[pos:]
        out.append(tail)
    return out


def _link_matches(
    tokens: list[Token], pattern: re.Pattern[str], html_for: Callable[[re.Match[str]], str | None]
) -> None:
    """Replace each match in text with ``html_for(match)``; code, link text and None stay as is."""
    for block in tokens:
        if not block.children:
            continue
        rebuilt: list[Token] = []
        in_link = 0
        for child in block.children:
            in_link += {"link_open": 1, "link_close": -1}.get(child.type, 0)
            if child.type != "text" or in_link or not pattern.search(child.content):
                rebuilt.append(child)
                continue
            rebuilt.extend(_split_text(child.content, pattern, html_for))
        block.children = rebuilt


_TASK_LINE = re.compile(r"^((?:\s*>)*\s*(?:[-*+]|\d+[.)])\s+\[)([ xX])(\])")


def _enable_task_checkboxes(tokens: list[Token]) -> None:
    """Make task checkboxes clickable and tag each with its 0-based source line."""
    for index, token in enumerate(tokens):
        if token.type != "list_item_open" or "task-list-item" not in str(token.attrGet("class")):
            continue
        if token.map is None:
            continue
        inline = next((t for t in tokens[index + 1 : index + 4] if t.type == "inline"), None)
        children = inline.children or [] if inline else []
        # The box is named by its own line, so a screen reader says what ticking it does.
        text = "".join(c.content for c in children if c.type in {"text", "code_inline"})
        label = escape(" ".join(text.split()), quote=True)
        for child in children:
            if child.type == "html_inline" and "task-list-item-checkbox" in child.content:
                child.content = child.content.replace(' disabled="disabled"', "").replace(
                    "<input ",
                    f'<input data-task-line="{token.map[0]}" name="task-{token.map[0]}" '
                    f'aria-label="{label or "Task"}" ',
                    1,
                )
                break


def heading_anchor(heading: str) -> str:
    """The id a heading gets on the item page, which ``[[Title#Heading]]`` links to."""
    return "h-" + re.sub(r"[\W_]+", "-", normalize_title(heading)).strip("-")


def _wikilink_html(link: Wikilink, ids: Sequence[str]) -> str:
    title, label = link.title, escape(link.shown)
    if len(ids) == 1:
        url = item_page_url(ids[0]) + (f"#{heading_anchor(link.heading)}" if link.heading else "")
        return f'<a class="wikilink" href="{escape(url)}">{label}</a>'
    if ids:
        return (
            f'<a class="wikilink ambiguous" href="/console?q={quote(title)}" '
            f'title="{len(ids)} items share this title">{label}</a>'
        )
    return (
        f'<span class="wikilink unresolved" role="button" tabindex="0" '
        f'data-create-title="{escape(title)}" '
        f'title="No note with this title yet - click to create">'
        f"{label}</span>"
    )


def _expand_wikilinks(
    tokens: list[Token], resolved: Mapping[str, Sequence[str]], *, create_missing: bool = True
) -> None:
    """Turn ``[[Title]]`` in text into links; code, link text and internal refs are left alone."""

    def html_for(match: re.Match[str]) -> str | None:
        link = parse_wikilink(match)
        if link is None:
            return None
        ids = resolved.get(normalize_title(link.title), ())
        if not ids and not create_missing:
            return escape(match.group(0))
        return _wikilink_html(link, ids)

    _link_matches(tokens, WIKILINK, html_for)


def _demote_headings(tokens: list[Token]) -> None:
    """Move every heading one level down: the page's own title is the h1, a body ``#`` is an h2."""
    for token in tokens:
        if token.type in ("heading_open", "heading_close") and token.tag in _HEADING_TAGS:
            token.tag = f"h{min(int(token.tag[1]) + 1, 6)}"


def _name_headings(tokens: list[Token]) -> None:
    """Give each heading the id a link to it uses; the first of two equal headings keeps it."""
    used: set[str] = set()
    for token, inline in pairwise(tokens):
        if token.type != "heading_open":
            continue
        words = (c.content for c in inline.children or [] if c.type in {"text", "code_inline"})
        anchor = heading_anchor("".join(words))
        if anchor != "h-" and anchor not in used:
            used.add(anchor)
            token.attrSet("id", anchor)


_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})


# A mention token stands in the parsed text as a private-use marker around a per-render nonce and
# its index, so markdown never reads its "[Name](person:id)" as a link and a body that happens to
# hold those characters cannot point at a chip; code keeps the token as written.
@dataclass(frozen=True, slots=True)
class _Marks:
    pattern: re.Pattern[str]
    chips: list[str]
    raw: list[str]

    def chip(self, match: re.Match[str]) -> str:
        return self.chips[int(match.group(1))]

    def unmark(self, text: str) -> str:
        return self.pattern.sub(lambda m: self.raw[int(m.group(1))], text)


def _mark_mentions(text: str) -> tuple[str, _Marks]:
    nonce = secrets.token_hex(4)
    marks = _Marks(re.compile(f"\ue000{nonce}:(\\d+)\ue001"), [], [])

    def mark(mention: Mention) -> str:
        marks.chips.append(
            f'<span class="mention" data-person="{escape(mention.person_id)}">'
            f"@{escape(mention.name)}</span>"
        )
        marks.raw.append(text[mention.start : mention.end])
        return f"\ue000{nonce}:{len(marks.chips) - 1}\ue001"

    return replace_mentions(text, mark), marks


def _split_marked(content: str, marks: _Marks) -> list[Token]:
    return _split_text(content, marks.pattern, marks.chip)


def _show_mentions(tokens: list[Token], marks: _Marks) -> None:
    """Put each marked mention back: a chip in text, the token as written in code."""
    if not marks.chips:
        return
    for block in tokens:
        if block.type in ("code_block", "fence"):
            block.content = marks.unmark(block.content)
        if not block.children:
            continue
        rebuilt: list[Token] = []
        for child in block.children:
            if child.type == "code_inline":
                child.content = marks.unmark(child.content)
            if child.type != "text" or not marks.pattern.search(child.content):
                rebuilt.append(child)
                continue
            rebuilt.extend(_split_marked(child.content, marks))
        block.children = rebuilt


def render_markdown(
    text: str,
    wikilinks: Mapping[str, Sequence[str]] | None = None,
    *,
    create_missing: bool = True,
    numbers: Mapping[int, str] | None = None,
    heading_ids: bool = False,
) -> str:
    """Render markdown text to safe HTML with internal-link rewriting.

    ``wikilinks`` maps ``normalize_title(title)`` to matching item ids; when given, ``[[Title]]``
    becomes a link (one match), a disambiguation link (several) or a "create" affordance (none);
    ``create_missing=False`` leaves an unmatched one as text, for a page with no way to create it.
    ``numbers`` maps the item numbers the text quotes (``item_numbers_in``) to item ids; each
    ``#123`` found there links to its item.
    ``heading_ids`` gives headings the ids ``[[Title#Heading]]`` links to, for a page with one body.
    Headings are demoted one level so the body never adds a second h1 to the page.
    """
    marked, marks = _mark_mentions(text)
    tokens = _MD.parse(marked)
    _show_mentions(tokens, marks)
    _link_internal_refs(tokens)
    _demote_headings(tokens)
    if heading_ids:
        _name_headings(tokens)
    # Boxes are named from their line's text, and a [[Title #12]] is one link, before #12 is.
    _enable_task_checkboxes(tokens)
    if wikilinks is not None:
        _expand_wikilinks(tokens, wikilinks, create_missing=create_missing)
    if numbers:
        _link_item_numbers(tokens, numbers)
    return str(_MD.renderer.render(tokens, _MD.options, {}))


async def render_markdown_off_loop(
    text: str,
    wikilinks: Mapping[str, Sequence[str]] | None = None,
    *,
    create_missing: bool = True,
    numbers: Mapping[int, str] | None = None,
    heading_ids: bool = False,
) -> str:
    """:func:`render_markdown`, on a worker thread when ``text`` is long (it is CPU-bound)."""
    if len(text) <= _INLINE_RENDER_MAX_CHARS:
        return render_markdown(
            text,
            wikilinks,
            create_missing=create_missing,
            numbers=numbers,
            heading_ids=heading_ids,
        )
    return await asyncio.to_thread(
        render_markdown,
        text,
        wikilinks,
        create_missing=create_missing,
        numbers=numbers,
        heading_ids=heading_ids,
    )


def task_lines(body: str) -> frozenset[int]:
    """The 0-based source lines that hold a real task checkbox (not code or quoted text)."""
    tokens = _MD.parse(body)
    return frozenset(
        token.map[0]
        for token in tokens
        if token.type == "list_item_open"
        and "task-list-item" in str(token.attrGet("class"))
        and token.map is not None
    )


def toggle_task_line(body: str, line: int, checked: bool) -> str:
    """Return ``body`` with the task checkbox on 0-based source ``line`` set to ``checked``."""
    lines = body.split("\n")
    if not 0 <= line < len(lines):
        raise ValidationError(field="line", reason=f"out of range: {line}")
    match = _TASK_LINE.match(lines[line]) if line in task_lines(body) else None
    if match is None:
        raise ValidationError(field="line", reason=f"{line} is not a task item; reload the page")
    mark = "x" if checked else " "
    lines[line] = f"{match.group(1)}{mark}{match.group(3)}{lines[line][match.end() :]}"
    return "\n".join(lines)
