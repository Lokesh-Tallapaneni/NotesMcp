"""One sized, sourced pack of what the notes say about a question: the matches, then what is a step
or two away from them (links, blockers, parents and records)."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, NotRequired, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.models import LOCAL_SOURCE, Item
from notesmcp.core.relationships import Graph
from notesmcp.core.sections import outline
from notesmcp.services.record_reader import RecordReader

MIN_CHARS: Final = 1_000
MAX_CHARS: Final = 60_000
MAX_STEPS: Final = 2
_MATCHES: Final = 8
_LINKED: Final = 12
# Fewer notes than this holding every word, and notes holding some of them are read too.
_ENOUGH: Final = 3
_GAP: Final = "\n\n[...]\n\n"
# A passage shorter than this tells too little to be worth its place.
_MIN_PASSAGE: Final = 200
_WORD = re.compile(r"[^\W_]+")
_FILTER = re.compile(r'\w+:"[^"]*"|\w+:\S+|[\w.-]*#[\w-]+')
# Words of a question that say nothing about its subject.
_ASKING: Final = frozenset(
    re.findall(
        r"\w+",
        """a about all an and any are as at be been but by can could did do does for from had has
        have how i if in into is it its know me my need of on or our should so some tell than that
        the their them there these they this those to us was we were what when where which who
        whom whose why will with would you your""",
    )
)


class Passage(TypedDict):
    id: str
    ref: str | None
    title: str
    source: str
    updated_at: str
    why: str
    text: str
    truncated: bool
    # The headings a cut passage was taken from.
    headings: NotRequired[list[str]]
    # When the item's source was last read; absent for what is kept on this server.
    synced_at: NotRequired[str]
    # The record's type, when the passage is a record and not an item.
    record_type: NotRequired[str]


class LeftOut(TypedDict):
    id: str
    title: str
    why: str


class ContextPack(TypedDict):
    passages: list[Passage]
    left_out: list[LeftOut]
    chars: int


@dataclass(frozen=True, slots=True)
class _Found:
    """An item or a record to quote; ``near`` when it was reached from a match."""

    id: str
    title: str
    body: str
    updated_at: str
    why: str
    ref: str | None = None
    source: str = LOCAL_SOURCE
    near: bool = False
    record_type: str | None = None


def _from_item(item: Item, why: str, *, near: bool = False) -> _Found:
    return _Found(
        id=str(item.id),
        title=item.title,
        body=item.body,
        updated_at=item.updated_at.isoformat(),
        why=why,
        ref=item.ref,
        source=item.source,
        near=near,
    )


async def gather_context(
    svc: AggregatorService,
    *,
    question: str,
    item_id: str | None,
    max_chars: int,
    steps: int = 1,
) -> ContextPack:
    """What the notes say about ``question`` (and around ``item_id``) in ``max_chars`` of text."""
    if not MIN_CHARS <= max_chars <= MAX_CHARS:
        raise ValidationError(
            field="max_chars", reason=f"must be between {MIN_CHARS} and {MAX_CHARS}"
        )
    if not 1 <= steps <= MAX_STEPS:
        raise ValidationError(field="steps", reason=f"must be between 1 and {MAX_STEPS}")
    filters, words = _question_words(question)
    if not filters and not words and item_id is None:
        raise ValidationError(field="question", reason="give words to look for, or an item_id")
    found: list[_Found] = []
    if item_id is not None:
        asked = (await svc.get_item(as_item_id(item_id))).item
        found.append(_from_item(asked, "the item asked about"))
    seen = {f.id for f in found}
    found += [
        _from_item(item, "matches the question")
        for item in await _matches(svc, filters, words)
        if str(item.id) not in seen
    ]
    reached = found
    graph = await svc.relationship_graph()
    for _ in range(steps):
        reached = await _near(svc, graph, reached, {f.id for f in found})
        found = found + reached
    synced: dict[str, str] = {}
    for source in {f.source for f in found} - {LOCAL_SOURCE}:
        at, _error = await svc.cache.get_source_sync_state(source)
        if at is not None:
            synced[source] = at.isoformat()
    return await asyncio.to_thread(_pack, found, words, max_chars, synced)


def _question_words(question: str) -> tuple[list[str], list[str]]:
    """Its search filters (``project:x``, ``#12``) and the words that carry its subject."""
    filters = _FILTER.findall(question)
    words = [w.lower() for w in _WORD.findall(_FILTER.sub(" ", question))]
    return filters, list(dict.fromkeys(w for w in words if w not in _ASKING))


async def _matches(
    svc: AggregatorService, filters: Sequence[str], words: Sequence[str]
) -> list[Item]:
    """Items holding every word, then, when those are few, items holding some of them."""
    if not filters and not words:
        return []
    hits = await svc.search_with_snippets(" ".join([*filters, *words]), limit=_MATCHES)
    items = {str(hit.item.id): hit.item for hit in hits}
    if len(items) < _ENOUGH and len(words) > 1:
        some = " ".join([*filters, " OR ".join(words)])
        for hit in await svc.search_with_snippets(some, limit=_MATCHES):
            items.setdefault(str(hit.item.id), hit.item)
    return list(items.values())[:_MATCHES]


async def _near(
    svc: AggregatorService, graph: Graph, starts: Sequence[_Found], known: set[str]
) -> list[_Found]:
    """What is one step from ``starts``, the ones most of them lead to first."""
    votes: Counter[str] = Counter()
    why: dict[str, str] = {}
    records: set[str] = set()

    def reach(start: _Found, steps: Sequence[tuple[str, str]]) -> None:
        for other in dict.fromkeys(other for other, _ in steps):
            if other not in known:
                votes[other] += 1
                word = next(word for to, word in steps if to == other)
                why.setdefault(other, f"{word} {start.title!r}")

    items = [s for s in starts if s.record_type is None]
    by_item: dict[str, list[str]] = {}
    for row in await svc.cache.records.list_records_linked_to([s.id for s in items]):
        by_item.setdefault(str(row["item_id"]), []).append(str(row["record_id"]))
        records.add(str(row["record_id"]))
    for start in items:
        links = await svc.list_links(start.id)
        node = graph.nodes.get(start.id)
        steps = [(other, "blocks") for other in graph.blockers_of(start.id)]
        if node is not None and node.parent_id in graph.nodes:
            steps.append((str(node.parent_id), "parent of"))
        steps += [(str(r["item_id"]), "linked from") for r in links["outgoing"]]
        steps += [(str(r["item_id"]), "links to") for r in links["incoming"]]
        steps += [(record, "record linked to") for record in by_item.get(start.id, [])]
        reach(start, steps)
    for start in starts:
        if start.record_type is not None:
            linked = await svc.cache.records.list_record_item_links(start.id)
            reach(start, [(str(r["item_id"]), "linked to record") for r in linked])
    chosen = [other for other, _ in votes.most_common(_LINKED)]
    found = {
        str(item.id): _from_item(item, why[str(item.id)], near=True)
        for item in await svc.items_by_ids([c for c in chosen if c not in records])
        if not item.archived
    }
    found |= await _records(svc, [c for c in chosen if c in records], why)
    return [found[i] for i in chosen if i in found]


async def _records(
    svc: AggregatorService, record_ids: Sequence[str], why: dict[str, str]
) -> dict[str, _Found]:
    """Each record as ``field: value`` lines, its references by title."""
    reader = RecordReader(svc, {}, {})
    await reader.prefetch(record_ids)
    found: dict[str, _Found] = {}
    for record_id in record_ids:
        record = await reader.record(record_id)
        definition = await reader.definition(record["type_id"]) if record else None
        if record is None or definition is None:
            continue
        row = await reader.compact(definition, record, [f.name for f in definition.fields])
        found[record_id] = _Found(
            id=record_id,
            title=await reader.title(record),
            body="\n".join(
                f"{name}: {_shown(value)}"
                for name, value in row.items()
                if name not in ("id", "text_clipped")
            ),
            updated_at=str(record["updated_at"]),
            why=why[record_id],
            near=True,
            record_type=reader.type_names[record["type_id"]],
        )
    return found


def _shown(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _pack(
    found: Sequence[_Found], words: Sequence[str], max_chars: int, synced: dict[str, str]
) -> ContextPack:
    passages: list[Passage] = []
    left_out: list[LeftOut] = []
    left = max_chars
    for entry in found:
        # A match may take a third of the room and what is near it an eighth, so one long note
        # never crowds out the others.
        room = min(left, max_chars // (8 if entry.near else 3))
        if room < min(_MIN_PASSAGE, len(entry.body)):
            left_out.append({"id": entry.id, "title": entry.title, "why": entry.why})
            continue
        text, headings = _passage(entry.body, words, room)
        left -= len(text)
        passage: Passage = {
            "id": entry.id,
            "ref": entry.ref,
            "title": entry.title,
            "source": entry.source,
            "updated_at": entry.updated_at,
            "why": entry.why,
            "text": text,
            "truncated": text != entry.body,
        }
        if headings:
            passage["headings"] = headings
        if entry.source in synced:
            passage["synced_at"] = synced[entry.source]
        if entry.record_type is not None:
            passage["record_type"] = entry.record_type
        passages.append(passage)
    return {"passages": passages, "left_out": left_out, "chars": max_chars - left}


def _passage(body: str, words: Sequence[str], room: int) -> tuple[str, list[str]]:
    """The whole body when it fits, else its parts that hold most of ``words``, in order, and
    the headings they stand under."""
    if len(body) <= room:
        return body, []
    parts = _parts(body, room)
    # A stem-length prefix, so "pricing" also finds "price" parts the search itself matched.
    stems = [w[:5] if len(w) > 5 else w for w in words]
    score = [sum(stem in part.lower() for stem in stems) for _, part in parts]
    taken: set[int] = set()
    used = 0
    for n in sorted(range(len(parts)), key=lambda n: (-score[n], n)):
        cost = len(parts[n][1]) + len(_GAP)
        if used + cost <= room and (score[n] or not taken):
            taken.add(n)
            used += cost
    if not taken:
        return body[:room], []
    shown = [parts[n] for n in sorted(taken)]
    headings = list(dict.fromkeys(heading for heading, _ in shown if heading))
    return _GAP.join(part for _, part in shown), headings


def _parts(body: str, room: int) -> list[tuple[str, str]]:
    """The body cut at its headings, and a part too long for ``room`` at its blank lines, each
    with the heading it stands under."""
    sections = outline(body)
    ends = [*(section.start for section in sections[1:]), len(body)]
    parts: list[tuple[str, str]] = []
    for section, end in zip(sections, ends, strict=True):
        part = body[section.start : end].strip()
        pieces = [part] if len(part) + len(_GAP) <= room else re.split(r"\n\s*\n", part)
        parts += [(section.heading, p[: room - len(_GAP)]) for p in pieces if p.strip()]
    return parts
