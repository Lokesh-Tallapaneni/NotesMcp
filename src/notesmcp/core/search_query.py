"""One search query syntax shared by the MCP tool, the console and the command palette.

``login page source:github project:"Billing" #urgent is:open assignee:me type:Bug due:overdue``
becomes free text plus structured filters. Unknown ``word:`` prefixes stay free text; recognised
prefixes with an invalid value raise ``ValidationError`` so a typo is reported, not ignored.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import timedelta

from notesmcp.core.clock import LocalDay
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ItemQuery

__all__ = ["ParsedQuery", "parse_search_query", "unknown_filter_reason"]

_TOKEN = re.compile(r'\w+:"[^"]*"|\w+:\S*|"[^"]*"|\S+')
_TAG = re.compile(r"^#([\w-]+)$")
# "#123" is an item's number and "repo#42" or "AB#1234" a source's own; a tag of digits is tag:123.
_REF = re.compile(r"^[\w.-]*#\d+$")
_NUMBER = re.compile(r"^#(\d+)$")
# Item numbers are 64-bit integers in both databases.
_MAX_NUMBER = 2**63 - 1
_NUMBER_DIGITS = len(str(_MAX_NUMBER))
# doing/snoozed/stale are the console scopes and archived the Archive page's rows; done:yes|no
# and assigned:me are the palette's older spellings of is:done|open and assignee:me.
_FLAGS = frozenset(
    {"open", "done", "overdue", "blocked", "task", "note", "doing", "snoozed", "stale", "archived"}
)
_YES = frozenset({"yes", "true", "1"})
_NO = frozenset({"no", "false", "0"})
_DUE = frozenset({"today", "overdue", "week", "none"})
_KEYS = frozenset(
    {
        "source",
        "project",
        "is",
        "assignee",
        "type",
        "state",
        "due",
        "tag",
        "done",
        "assigned",
        "mention",
    }
)


@dataclass(slots=True, frozen=True)
class ParsedQuery:
    text: str = ""
    source: str | None = None
    project: str | None = None
    tags: tuple[str, ...] = ()
    flags: frozenset[str] = field(default_factory=frozenset)
    assignee: str | None = None
    mention: str | None = None
    type: str | None = None
    state: str | None = None
    due: str | None = None
    # An item reference: "#123" (this server's number) or a source's own ("repo#42", "AB#1234").
    ref: str | None = None

    @property
    def has_filters(self) -> bool:
        return bool(
            self.source
            or self.project
            or self.tags
            or self.flags
            or self.assignee
            or self.mention
            or self.type
            or self.state
            or self.due
            or self.ref
        )

    @property
    def number(self) -> int | None:
        """This server's item number when the reference is ``#123``; None for a source's own."""
        found = _NUMBER.match(self.ref or "")
        return int(_significant(found.group(1)) or "0") if found else None

    def to_filters(self, day: LocalDay, *, stale_days: int = 14) -> ItemQuery:
        """The structured part of the query as search filters; ``due:today|week`` are local days."""
        flags = self.flags
        due = self.due
        now = day.clock()
        today = day.today()
        window = due in {"today", "week"}
        filters = ItemQuery(
            project_name=self.project,
            tags=(*self.tags, *(("doing",) if "doing" in flags else ())),
            done=True if "done" in flags else False if "open" in flags else None,
            is_task=True if "task" in flags else False if "note" in flags else None,
            blocked="blocked" in flags,
            assigned_to_me=True if (self.assignee or "").lower() == "me" else None,
            assignee=None if (self.assignee or "me").lower() == "me" else self.assignee,
            mention=self.mention.lstrip("@") if self.mention else None,
            item_type=self.type,
            state=self.state,
            # Overdue means the due DAY has passed (like the task status), not just the due time.
            overdue_before=day.start_of(today) if "overdue" in flags or due == "overdue" else None,
            due_from=day.start_of(today) if window else None,
            due_until=(
                day.start_of(today + timedelta(days=1 if due == "today" else 7)) if window else None
            ),
            no_due=due == "none",
            snoozed_after=now if "snoozed" in flags else None,
            archived_only="archived" in flags,
            number=self.number,
        )
        if "stale" in flags:
            filters = filters.merge(
                ItemQuery(is_task=True, done=False, updated_before=now - timedelta(days=stale_days))
            )
        return filters


def _hint(value: str, allowed: frozenset[str]) -> str:
    """``is:waitng`` -> " (did you mean 'waiting'?)" when one allowed value is close enough."""
    close = difflib.get_close_matches(value.lower(), sorted(allowed), n=1, cutoff=0.6)
    return f" (did you mean '{close[0]}'?)" if close else ""


def _list(values: frozenset[str]) -> str:
    return ", ".join(sorted(values))


def unknown_filter_reason(key: str, value: str, kind: str, allowed: frozenset[str]) -> str:
    """The sentence refusing ``key:value``, which is not one of ``allowed``, with the choices.

    "The filter is:waitng is not a search filter (did you mean 'waiting'?). Try one of: ...".
    A whole sentence, so the search box shows it without the field name in front.
    """
    return (
        f"The filter {key}:{value} is not {kind}{_hint(value, allowed)}. "
        f"Try one of: {_list(allowed)}."
    )


def _unquote(value: str) -> str:
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value


# Flag pairs no item can satisfy at once ("stale" means an open, untouched task).
_CONTRADICTIONS = (
    frozenset({"open", "done"}),
    frozenset({"task", "note"}),
    frozenset({"done", "stale"}),
    frozenset({"note", "stale"}),
)


def _significant(digits: str) -> str:
    """``digits`` (any script's decimal digits) as ASCII without leading zeros: #0…01 is item 1."""
    return "".join(str(unicodedata.decimal(c)) for c in digits).lstrip("0")


def _require_item_number(token: str) -> None:
    """Refuse ``#123`` past what the database stores as a number, which no item can have."""
    found = _NUMBER.match(token)
    # The length check comes before int(), which refuses more than 4,300 digits.
    digits = _significant(found.group(1)) if found else ""
    if found and (len(digits) > _NUMBER_DIGITS or int(digits or "0") > _MAX_NUMBER):
        raise ValidationError(
            field="query", reason=f"{token[:24]} is too large to be an item's number."
        )


def parse_search_query(raw: str) -> ParsedQuery:
    """Split ``raw`` into free text and structured filters."""
    words: list[str] = []
    tags: list[str] = []
    flags: set[str] = set()
    values: dict[str, str] = {}
    for token in _TOKEN.findall(raw or ""):
        key, sep, value = token.partition(":")
        key = key.lower()
        if sep and key in _KEYS:
            value = _unquote(value)
            if not value:
                words.append(token)
                continue
            if key == "is":
                if value.lower() not in _FLAGS:
                    raise ValidationError(
                        field="query",
                        reason=unknown_filter_reason("is", value, "a search filter", _FLAGS),
                    )
                flags.add(value.lower())
            elif key == "due":
                if value.lower() not in _DUE:
                    raise ValidationError(
                        field="query",
                        reason=unknown_filter_reason("due", value, "a due filter", _DUE),
                    )
                values["due"] = value.lower()
            elif key == "tag":
                tags.append(value.lstrip("#"))
            elif key == "done":
                if value.lower() not in _YES | _NO:
                    raise ValidationError(
                        field="query", reason=f"The filter done:{value} must be yes or no."
                    )
                flags.add("done" if value.lower() in _YES else "open")
            elif key == "assigned":
                values["assignee"] = value
            else:
                values[key] = value
            continue
        if _REF.match(token) and "ref" not in values:
            _require_item_number(token)
            values["ref"] = token
            continue
        tag = _TAG.match(token)
        if tag:
            tags.append(tag.group(1))
        else:
            words.append(_unquote(token) if token.startswith('"') else token)
    for pair in _CONTRADICTIONS:
        if pair <= flags:
            first, second = sorted(pair)
            raise ValidationError(
                field="query",
                reason=f"The filters is:{first} and is:{second} cannot both hold; keep one.",
            )
    return ParsedQuery(
        text=" ".join(words),
        source=values.get("source"),
        project=values.get("project"),
        tags=tuple(tags),
        flags=frozenset(flags),
        assignee=values.get("assignee"),
        mention=values.get("mention"),
        type=values.get("type"),
        state=values.get("state"),
        due=values.get("due"),
        ref=values.get("ref"),
    )
