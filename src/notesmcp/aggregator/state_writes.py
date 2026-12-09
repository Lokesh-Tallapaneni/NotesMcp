"""Done, reopen, body and due: writes that go to the item's provider first, then the cache."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._row import (
    row_to_item,
)
from notesmcp.aggregator.agent_rules import guard
from notesmcp.core.errors import (
    BlockedByDependenciesError,
    ValidationError,
)
from notesmcp.core.ids import (
    ItemId,
)
from notesmcp.core.models import (
    Item,
)
from notesmcp.providers.contract import people_capable

if TYPE_CHECKING:
    pass
from notesmcp.aggregator.write_base import WriteBase

logger = logging.getLogger(__name__)


def _require_task(row: Any, verb: str) -> None:
    """Completing and reopening are for tasks only, on every route (bulk skips notes alike)."""
    if not bool(row["is_task"]):
        raise ValidationError(
            field="is_task",
            reason=f"Only tasks can be {verb}. This item is a note; turn it into a task first.",
        )


class StateWrites(WriteBase):
    """State changes for local and synced items alike, through ``_apply_mutation``."""

    if TYPE_CHECKING:  # the follow-up of a repeating task, from RecurrenceWrites

        async def _spawn_next_occurrence(self, done: Item) -> None: ...

        async def _withdraw_next_occurrence(
            self, item_id: ItemId, follow_up: str | None
        ) -> None: ...

        async def _open_follow_up(self, item_id: ItemId) -> str | None: ...

    async def set_body(
        self, item_id: ItemId, body: str, *, expected_updated_at: datetime | None = None
    ) -> Item:
        now = self._clock()
        row = await self._require_item(str(item_id))
        await self._check_mentions(row, body, "body", kept=str(row.get("body") or ""))
        source = self._sources.get(str(row["source"]))
        stored = body
        if people_capable(source, str(row["source"])):
            stored = source.body_as_read_back(body)
        item = await self._apply_mutation(
            item_id,
            op="set_body",
            field_updates={"body": stored, "updated_at": now.isoformat()},
            remote_kwargs={"body": body},
            expected_updated_at=expected_updated_at,
        )
        await self._body_changed(str(item_id), stored, op="set_body", source=item.source)
        return item

    async def mark_done(
        self,
        item_id: ItemId,
        *,
        force: bool = False,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        row = await self._require_item(str(item_id))
        self._check_expected(row, expected_updated_at)
        _require_task(row, "marked done")
        if bool(row["done"]):
            # Already done: keep its done time; a follow-up an earlier try could not create is
            # created now.
            done_item = await self._enrich(row_to_item(row))
            await asyncio.shield(self._spawn_next_occurrence(done_item))
            return done_item
        if not force:
            blocker_ids = await self._cache.list_blockers(item_id=str(item_id))
            blocker_rows = {
                str(r["id"]): r for r in await self._cache.get_item_rows_by_ids(list(blocker_ids))
            }
            unresolved: list[ItemId] = []
            for bid in blocker_ids:
                blocker_row = blocker_rows.get(str(bid))
                if (
                    blocker_row is not None
                    and bool(blocker_row["is_task"])
                    and not bool(blocker_row["done"])
                    and not bool(blocker_row["archived"])
                ):
                    unresolved.append(ItemId(bid))
            if unresolved:
                raise BlockedByDependenciesError(blocker_ids=tuple(unresolved))
        now = self._clock()
        done = await self._apply_mutation(
            item_id,
            op="mark_done",
            field_updates={
                "done": True,
                "done_at": now.isoformat(),
                "updated_at": now.isoformat(),
            },
            remote_kwargs={},
            expected_updated_at=expected_updated_at,
        )
        # Shielded: a client leaving mid-request must not strand a follow-up without its rule.
        await asyncio.shield(self._spawn_next_occurrence(done))
        return done

    async def mark_undone(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> Item:
        _require_task(await self._require_item(str(item_id)), "reopened")
        follow_up = await self._open_follow_up(item_id)
        if follow_up is not None:
            # Taking the follow-up back archives it: a held archive must stop the reopen too.
            await guard(self._cache, "archive_item", item_id=follow_up, synced=False, is_note=False)
        now = self._clock()
        reopened = await self._apply_mutation(
            item_id,
            op="mark_undone",
            field_updates={
                "done": False,
                "done_at": None,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={},
            expected_updated_at=expected_updated_at,
        )
        await self._withdraw_next_occurrence(item_id, follow_up)
        return reopened

    async def set_due(self, item_id: ItemId, due: datetime | None) -> Item:
        now = self._clock()
        return await self._apply_mutation(
            item_id,
            op="set_due",
            field_updates={
                "due_at": due.isoformat() if due else None,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={"due_at": due},
        )
