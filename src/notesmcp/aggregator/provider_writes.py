"""Writes only a provider can do: comments, assignee, remote status, repeat and labels."""

from __future__ import annotations

import dataclasses
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._change_log import mark_replayed
from notesmcp.aggregator._idempotency import (
    _fingerprint,
    validate_idempotency_key,
)
from notesmcp.aggregator._row import (
    row_to_item,
)
from notesmcp.core.errors import (
    ValidationError,
)
from notesmcp.core.ids import (
    ItemId,
)
from notesmcp.core.models import (
    Item,
    is_local,
    normalize_tag_name,
    validate_assignee,
    validate_comment_body,
)
from notesmcp.providers.contract import Comment, searchable

if TYPE_CHECKING:
    pass
from notesmcp.aggregator.write_base import WriteBase

logger = logging.getLogger(__name__)


def _payload_with_repeat(raw_payload: object, phrase: str | None) -> str:
    """The cached provider payload with its ``due`` recurrence set to what was just written."""
    try:
        payload = json.loads(str(raw_payload)) if raw_payload else {}
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    due = payload.get("due")
    due = dict(due) if isinstance(due, dict) else {}
    if phrase is None:
        due["is_recurring"] = False
    else:
        due.update(is_recurring=True, string=phrase)
    payload["due"] = due
    return json.dumps(payload)


def _stored_comment(response: str | None, body: str) -> Comment:
    """The comment a replayed key first created; a key stored without one names only the body."""
    if response is None:
        return Comment(author="", body=body, created_at="")
    return Comment(**json.loads(response))


class ProviderWrites(WriteBase):
    """Writes sent to an item's provider; a local item answers where it has a local field."""

    async def add_comment(
        self,
        item_id: ItemId,
        body: str,
        *,
        idempotency_key: str | None = None,
        expected_updated_at: datetime | None = None,
    ) -> Comment:
        """Append a comment to the remote item and return it as the provider stored it.

        Comments are append-only on every supported remote and have no first-class
        representation in the unified cache, so this skips ``_apply_mutation`` and just calls
        ``_remote_write``. A repeated ``idempotency_key`` posts nothing and answers the comment
        the first call created. At least once, not exactly once: the provider has no key of its
        own, so a crash between its answer and saving the key lets a retry post the comment again.
        """
        body = validate_comment_body(body)
        row = await self._require_item(str(item_id))
        self._require_provider_item(row, "add_comment")
        await self._guard_row(row, "add_comment")
        key = validate_idempotency_key(idempotency_key) if idempotency_key is not None else None
        request_hash = _fingerprint({"item_id": str(item_id), "body": body})
        async with self._locks[str(row["source"])]:
            if key is not None:
                record = await self._replayed_record("comment", key, request_hash)
                if record is not None:
                    mark_replayed()
                    return _stored_comment(record.response, body)
            row = await self._current_row(item_id, expected_updated_at)
            posted: Comment = await self._remote_write(row, op="add_comment", body=body)
            if key is not None:
                await self._remember_key(
                    "comment",
                    key,
                    str(item_id),
                    request_hash,
                    response=json.dumps(dataclasses.asdict(posted)),
                )
            return posted

    async def set_assignee(
        self,
        item_id: ItemId,
        assignee: str | None,
        *,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        """Set or clear the remote assignee. Local ``assigned_to_me`` is
        recomputed from the new value vs the source's known identity.

        Identity match delegates to the source's ``identity_matches`` (case-insensitive unless
        the source overrides it) so the flag agrees with the next sync.
        """
        row = await self._require_item(str(item_id))
        if is_local(str(row["source"])):
            self._check_expected(row, expected_updated_at)
            return await self._set_local_assignee(item_id, assignee)
        self._require_provider_item(row, "set_assignee")
        name = validate_assignee(assignee)
        now = self._clock()
        source = self._sources.get(str(row["source"]))
        is_me = bool(name) and source is not None and source.identity_matches(name or "")
        await self._apply_mutation(
            item_id,
            op="set_assignee",
            field_updates={
                "assigned_to_me": 1 if is_me else 0,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={"assignee": name},
            expected_updated_at=expected_updated_at,
        )
        # The source took it: show it now, as labels are; the item's next sync replaces it.
        await self._cache.set_assignee(str(item_id), name)
        updated = await self._read_back(str(item_id), "after setting the assignee")
        return await self._enrich(row_to_item(updated))

    async def _set_local_assignee(self, item_id: ItemId, assignee: str | None) -> Item:
        """A local item's assignee is free text kept beside it; empty clears it."""
        name = validate_assignee(assignee)
        if (await self._cache.get_assignees([str(item_id)])).get(str(item_id)) == name:
            # Unchanged: the version stays, so another client's If-Match still holds.
            return await self._enrich(row_to_item(await self._read_back(str(item_id), "assignee")))
        await self._cache.set_assignee(str(item_id), name)
        return await self._apply_mutation(
            item_id,
            op="set_assignee",
            field_updates={"updated_at": self._clock().isoformat()},
            remote_kwargs={},
        )

    async def import_remote(self, source: str, external_id: str) -> str:
        """Store one provider item in the cache like a synced one; returns the local item id."""
        provider = self._sources.get(source)
        if not searchable(provider, source):
            importable = sorted(name for name, p in self._sources.items() if searchable(p, name))
            raise ValidationError(
                field="source",
                reason=(
                    f"{source!r} items cannot be imported one by one; import_remote takes a "
                    "`remote_hits` entry from search, from one of: "
                    f"{', '.join(importable) or 'none enabled'}"
                ),
            )
        return await provider.import_remote(external_id)

    async def check_provider_writes(
        self,
        item_id: ItemId,
        ops: Sequence[str],
        *,
        assignee: str | None = None,
        expected_updated_at: datetime | None = None,
    ) -> None:
        """Refuse, before anything is written, provider writes that the item or a rule rules out."""
        row = await self._require_item(str(item_id))
        for op in ops:
            if op == "set_assignee" and is_local(str(row["source"])):
                validate_assignee(assignee)
                continue
            self._require_provider_item(row, op)
            await self._guard_row(row, op)
        self._check_expected(row, expected_updated_at)

    async def set_remote_status(
        self, item_id: ItemId, status: str, *, expected_updated_at: datetime | None = None
    ) -> None:
        """Push a status string to the remote source's native state machine.

        Each provider maps the string to its own state field. The local cache row
        has no status column, so after the remote write returns we fire a
        non-blocking on-access sync for that source — that way the cache's
        derived ``done`` / ``open`` state catches up without the caller
        having to remember to ``sync_source`` separately.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        self._require_provider_item(row, "set_remote_status")
        await self._guard_row(row, "set_remote_status")
        async with self._locks[source_name]:
            row = await self._current_row(item_id, expected_updated_at)
            await self._remote_write(row, op="set_remote_status", status=status)
        # Best-effort post-write sync. Errors here must not mask the success
        # of the remote write; _on_access_sync already swallows failures. We
        # piggy-back on the existing strong-ref set so the task isn't GC'd
        # mid-flight.
        self._sync.spawn_on_access_sync(source_name)

    async def set_remote_repeat(
        self, item_id: ItemId, phrase: str | None, *, expected_updated_at: datetime | None = None
    ) -> None:
        """Make a provider task repeat at its source (the provider repeats the task itself)."""
        row = await self._require_item(str(item_id))
        self._require_provider_item(row, "set_remote_repeat")
        await self._guard_row(row, "set_remote_repeat")
        source_name = str(row["source"])
        async with self._locks[source_name]:
            row = await self._current_row(item_id, expected_updated_at)
            await self._remote_write(row, op="set_repeat", phrase=phrase)
            async with self._healing_drift("set_remote_repeat", source_name, str(item_id)):
                await self._write_cache_row(
                    {**row, "raw_payload": _payload_with_repeat(row.get("raw_payload"), phrase)}
                )

    async def _current_row(
        self, item_id: ItemId, expected_updated_at: datetime | None
    ) -> dict[str, Any]:
        """The row as it is now, under the source lock: a sync that held the lock may have
        refiled it, and a write must reach the item where it now lives."""
        row = await self._require_item(str(item_id))
        self._check_expected(row, expected_updated_at)
        return row

    async def _remote_label_write(
        self,
        item_id: ItemId,
        label: str,
        op: str,
        mirror: Callable[[], Awaitable[None]],
        expected_updated_at: datetime | None,
    ) -> Item:
        """Write a label change to the remote item, then mirror it in the local tags.

        If the remote write succeeds but the mirror raises, the divergence is logged at ERROR
        with ``tag_mirror_drift``, a sync of the source is scheduled to heal the cache, and the
        exception propagates.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        self._require_provider_item(row, op)
        await self._guard_row(row, op)
        async with self._locks[source_name]:
            row = await self._current_row(item_id, expected_updated_at)
            await self._remote_write(row, op=op, label=label)
            async with self._healing_drift(op, source_name, str(item_id), label=label):
                await mirror()
        refreshed = await self._read_back(str(item_id), "between remote write and read-back")
        return await self._enrich(row_to_item(refreshed))

    async def add_remote_label(
        self, item_id: ItemId, label: str, *, expected_updated_at: datetime | None = None
    ) -> Item:
        """Add a label to the remote item AND mirror it as a local tag."""

        async def mirror() -> None:
            tag = await self._get_or_create_tag(normalize_tag_name(label))
            await self._cache.add_item_tag(item_id=str(item_id), tag_id=str(tag.id))

        return await self._remote_label_write(
            item_id, label, "add_remote_label", mirror, expected_updated_at
        )

    async def remove_remote_label(
        self, item_id: ItemId, label: str, *, expected_updated_at: datetime | None = None
    ) -> Item:
        """Remove a label from the remote item AND drop the matching local tag."""

        async def mirror() -> None:
            existing = await self._cache.get_tag_by_name(normalize_tag_name(label))
            if existing is not None:
                await self._cache.remove_item_tag(item_id=str(item_id), tag_id=str(existing["id"]))

        return await self._remote_label_write(
            item_id, label, "remove_remote_label", mirror, expected_updated_at
        )
