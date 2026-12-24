"""Saved views: a name plus the choices made on one page.

A view belongs to a page, its scope: ``tasks`` (the Tasks page) or ``record_type:<id>`` (one
record type's table). Each page checks its own state and keeps its own cap.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import ConflictError, NotFoundError, ValidationError
from notesmcp.core.models import require_text
from notesmcp.core.records import FieldKind, RecordTypeDef, filter_operators, is_sortable
from notesmcp.security import scope as fence_scope

MAX_VIEWS = limits.MAX_SAVED_VIEWS
MAX_NAME = limits.MAX_SAVED_VIEW_NAME_CHARS
MAX_TEXT = 200
MAX_FILTERS = 10
MAX_COLS = 60
TASKS = "tasks"
RECORD_TYPE = "record_type:"
TABS = {"all", "overdue", "today", "waiting", "nodue"}
GROUPS = {"project", "status", "source", "due", "none"}
ORDERS = {"default", "due", "priority", "title"}
RECORD_KEYS = ("sort", "filters", "cols", "q", "layout", "group")
RECORD_LAYOUTS = {"table", "board"}
TASK_LAYOUTS = {"list", "board"}
DIRECTIONS = ("asc", "desc")


class SavedView(TypedDict):
    """A view as a route answers it: page, name, choices, and what the page can no longer show."""

    id: str
    scope: str
    name: str
    state: dict[str, Any]
    dropped: list[str]


def _refuse_unknown(raw: dict[str, Any], known: set[str] | tuple[str, ...]) -> None:
    for key in raw:
        if key not in known:
            raise ValidationError(
                field=f"state.{key}", reason=f"is not something this page saves ({key!r})"
            )


def _choice(value: Any, allowed: set[str], field: str, reason: str | None = None) -> str:
    """One of ``allowed``; any other value, a list or an object included, is refused."""
    if not isinstance(value, str) or value not in allowed:
        raise ValidationError(
            field=field, reason=reason or f"must be one of {', '.join(sorted(allowed))}"
        )
    return value


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise ValidationError(field=field, reason=f"must be text of at most {MAX_TEXT} characters")
    return value


def _clean_task_state(raw: dict[str, Any]) -> dict[str, Any]:
    """The choices the Tasks page understands; any other key is refused."""
    _refuse_unknown(raw, {"tab", "group", "order", "mine", "showDone", "q", "source", "layout"})
    state: dict[str, Any] = {}
    for key, allowed in (
        ("tab", TABS),
        ("group", GROUPS),
        ("order", ORDERS),
        ("layout", TASK_LAYOUTS),
    ):
        if key in raw:
            state[key] = _choice(raw[key], allowed, key)
    for key in ("mine", "showDone"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise ValidationError(field=key, reason="must be true or false")
            state[key] = raw[key]
    for key in ("q", "source"):
        if key in raw:
            state[key] = _text(raw[key], key)
    return state


def _sort_problem(definition: RecordTypeDef, sort: Any) -> str | None:
    if not isinstance(sort, str) or ":" not in sort:
        return "must be field:asc or field:desc"
    name, direction = sort.rsplit(":", 1)
    field = definition.field(name)
    if direction not in DIRECTIONS:
        return "must end in :asc or :desc"
    if field is None or not is_sortable(field):
        return f"{name!r} is not a field this type can be sorted by"
    return None


def _filter_problem(definition: RecordTypeDef, condition: Any) -> str | None:
    if not isinstance(condition, dict) or set(condition) != {"field", "op", "value"}:
        return "must be {field, op, value}"
    field = definition.field(condition["field"]) if isinstance(condition["field"], str) else None
    if field is None or condition["op"] not in filter_operators(field):
        return f"{condition['field']!r} cannot be filtered with {condition['op']!r}"
    value = condition["value"]
    if not isinstance(value, str) or not value or len(value) > MAX_TEXT:
        return f"its value must be text of 1 to {MAX_TEXT} characters"
    return None


def _group_problem(definition: RecordTypeDef, group: Any) -> str | None:
    """Why ``group`` cannot lay a board out: a board's columns are one enum field's options."""
    field = definition.field(group) if isinstance(group, str) else None
    if field is None or field.kind is not FieldKind.ENUM:
        return f"must name an enum field of {definition.name}"
    return None


def _column_names(definition: RecordTypeDef) -> set[str]:
    return {f.name for f in definition.fields if f.kind is not FieldKind.OBJECT}


def _clean_record_state(definition: RecordTypeDef, raw: dict[str, Any]) -> dict[str, Any]:
    """A table's sort, filters, columns and search, checked against the type as it is now."""
    _refuse_unknown(raw, RECORD_KEYS)
    state: dict[str, Any] = {}
    if raw.get("sort") is not None:
        problem = _sort_problem(definition, raw["sort"])
        if problem:
            raise ValidationError(field="state.sort", reason=problem)
        state["sort"] = raw["sort"]
    if "filters" in raw:
        filters = raw["filters"]
        if not isinstance(filters, list) or len(filters) > MAX_FILTERS:
            raise ValidationError(
                field="state.filters", reason=f"must be a list of at most {MAX_FILTERS} filters"
            )
        for index, condition in enumerate(filters):
            problem = _filter_problem(definition, condition)
            if problem:
                raise ValidationError(field=f"state.filters[{index}]", reason=problem)
        if filters:
            state["filters"] = filters
    if raw.get("cols") is not None:
        cols = raw["cols"]
        known = _column_names(definition)
        if (
            not isinstance(cols, list)
            or not all(isinstance(c, str) for c in cols)
            or not 0 < len(cols) <= MAX_COLS
            or len(set(cols)) != len(cols)
            or any(c not in known for c in cols)
        ):
            raise ValidationError(
                field="state.cols",
                reason=f"must name 1 to {MAX_COLS} different fields of {definition.name}",
            )
        state["cols"] = cols
    if raw.get("q"):
        state["q"] = _text(raw["q"], "state.q")
    if "layout" in raw:
        state["layout"] = _choice(
            raw["layout"], RECORD_LAYOUTS, "state.layout", "must be table or board"
        )
    if "group" in raw:
        problem = _group_problem(definition, raw["group"])
        if problem:
            raise ValidationError(field="state.group", reason=problem)
        state["group"] = raw["group"]
    return state


def _still_shown(
    definition: RecordTypeDef, state: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """The part of a stored state the type can still show, and the paths of what it cannot."""
    checked = ("sort", "filters", "cols", "group")
    shown: dict[str, Any] = {k: v for k, v in state.items() if k not in checked}
    dropped: list[str] = []
    if "sort" in state:
        if _sort_problem(definition, state["sort"]) is None:
            shown["sort"] = state["sort"]
        else:
            dropped.append("sort")
    kept = []
    for index, condition in enumerate(state.get("filters", [])):
        if _filter_problem(definition, condition) is None:
            kept.append(condition)
        else:
            dropped.append(f"filters[{index}]")
    if kept:
        shown["filters"] = kept
    known = _column_names(definition)
    cols = [c for c in state.get("cols", []) if c in known]
    dropped += [f"cols.{c}" for c in state.get("cols", []) if c not in known]
    if cols:
        shown["cols"] = cols
    if "group" in state:
        # A board grouped by a field that is gone shows as the table until another is picked.
        if _group_problem(definition, state["group"]) is None:
            shown["group"] = state["group"]
        else:
            dropped.append("group")
    return shown, dropped


async def _record_type(
    agg: AggregatorService, page: str, access: Literal["read", "write"]
) -> RecordTypeDef:
    type_id = page.removeprefix(RECORD_TYPE)
    missing = f"record type not found: {type_id}"
    row = await agg.cache.records.get_record_type(type_id) if type_id else None
    if row is None or row["archived"]:
        raise NotFoundError(missing)
    fence_scope.require_project(row["project_id"], access, missing=missing)
    return RecordTypeDef.from_json(row["schema"])


def _require_scope(page: str) -> None:
    if page != TASKS and not page.startswith(RECORD_TYPE):
        raise ValidationError(field="scope", reason="must be tasks or record_type:<id>")


async def list_views(agg: AggregatorService, page: str) -> list[dict[str, Any]]:
    """One page's views, oldest first; a record type's views as much as the type still shows."""
    _require_scope(page)
    views = await agg.cache.list_saved_views(page)
    if page == TASKS:
        return [{**view, "dropped": []} for view in views]
    definition = await _record_type(agg, page, "read")
    answered = []
    for view in views:
        state, dropped = _still_shown(definition, view["state"])
        answered.append({**view, "state": state, "dropped": dropped})
    return answered


def _clean_name(name: str) -> str:
    clean = require_text(name, "name").strip()
    if not clean:
        raise ValidationError(field="name", reason="a view needs a name")
    if len(clean) > MAX_NAME:
        raise ValidationError(field="name", reason=f"a name is at most {MAX_NAME} characters")
    return clean


async def create_view(
    agg: AggregatorService, page: str, name: str, state: dict[str, Any]
) -> dict[str, Any]:
    """Validate and store a view on its page."""
    _require_scope(page)
    clean = _clean_name(name)
    if not isinstance(state, dict):
        raise ValidationError(field="state", reason="must be an object")
    if page == TASKS:
        checked = _clean_task_state(state)
    else:
        checked = _clean_record_state(await _record_type(agg, page, "write"), state)
    if len(await agg.cache.list_saved_views(page)) >= MAX_VIEWS:
        raise ValidationError(field="name", reason=f"at most {MAX_VIEWS} saved views on a page")
    saved = await agg.cache.save_view(page, clean, checked)
    if saved is None:
        raise ConflictError(f"a view named {clean!r} already exists")
    return {**saved, "dropped": []}


async def rename_view(agg: AggregatorService, view_id: str, name: str) -> SavedView:
    """Give a view a new name; its choices stay as they are."""
    clean = _clean_name(name)
    if await agg.cache.get_saved_view(view_id) is None:
        raise NotFoundError(f"saved view not found: {view_id}")
    renamed = await agg.cache.rename_saved_view(view_id, clean)
    if renamed is None:
        raise ConflictError(f"a view named {clean!r} already exists")
    return SavedView(
        id=renamed["id"],
        scope=renamed["scope"],
        name=renamed["name"],
        state=renamed["state"],
        dropped=[],
    )


async def delete_view(agg: AggregatorService, view_id: str) -> None:
    """Remove a view; a key that cannot see it gets not found, as for a rename."""
    if await agg.cache.get_saved_view(view_id) is None:
        raise NotFoundError(f"saved view not found: {view_id}")
    if not await agg.cache.delete_saved_view(view_id):
        raise NotFoundError(f"saved view not found: {view_id}")
