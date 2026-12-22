"""Each item's short number (#123): taken from a counter as the item is first stored."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from notesmcp.storage.contract import Database

NUMBER = "(SELECT number FROM item_numbers n WHERE n.item_id = items.id) AS number"

_TAKE = (
    "INSERT INTO item_numbers (item_id, number) "
    "SELECT ?, next FROM item_number_next WHERE id = 1 "
    "AND NOT EXISTS (SELECT 1 FROM item_numbers WHERE item_id = ?)"
)


# Made with the first number (an empty database has no row), after that only ever moved up.
# SQLite reads ON after a bare FROM as a join, so the SELECT carries a WHERE.
_COUNTER = (
    "INSERT INTO item_number_next (id, next) "
    "SELECT 1, COALESCE(MAX(number), 0) + 1 FROM item_numbers WHERE 1 = 1 "
    "ON CONFLICT (id) DO NOTHING"
)


async def number_item(db: Database, item_id: str) -> None:
    """Give ``item_id`` the next number unless it has one; a number is never given twice."""
    await db.execute(_COUNTER)
    if await db.execute(_TAKE, (item_id, item_id)) > 0:
        await db.execute("UPDATE item_number_next SET next = next + 1 WHERE id = 1")


async def item_id_by_number(db: Database, number: int) -> str | None:
    row = await db.fetch_one("SELECT item_id FROM item_numbers WHERE number = ?", (number,))
    return str(row[0]) if row is not None else None
