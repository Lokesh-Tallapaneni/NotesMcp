"""The Activity list's query over the change log, and its filter by kind of change."""

from __future__ import annotations

from notesmcp.core.change_log import ops_of_kind

# The Activity log. Tags are joined on t.id itself, so each row looks its tag up by key; pages
# continue below an id (keyset), so changes logged between pages never repeat a row.
LIST_CHANGES_SQL = (
    "SELECT c.*, COALESCE(i.title, 'Tag ' || t.name, '(deleted item)') AS item_title, "
    "i.source AS item_source, i.is_task AS item_is_task, i.id IS NOT NULL AS item_exists "
    "FROM item_changes c "
    "LEFT JOIN items i ON i.id = c.item_id "
    "LEFT JOIN tags t ON c.item_id LIKE 'tag:%' AND t.id = substr(c.item_id, 5) "
    "{where} ORDER BY c.id DESC LIMIT ?"
)

_NOT_REFUSED = "c.op NOT LIKE 'refused:%'"


def kind_condition(kind: str) -> tuple[str, tuple[str, ...]]:
    """The condition on ``item_changes c`` for one of ``CHANGE_KINDS``, and its parameters."""
    if kind == "refused":
        return "c.op LIKE 'refused:%'", ()
    ops, held = ops_of_kind(kind)
    marks = ",".join("?" * len(ops))
    if held:
        return f"c.op IN ({marks})", tuple(ops)
    return f"c.op NOT IN ({marks}) AND {_NOT_REFUSED}", tuple(ops)
