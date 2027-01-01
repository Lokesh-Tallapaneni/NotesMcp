"""Every table of the migrated schema is placed in purge and in export, or excluded with a reason.

A new table that holds item ids must be added to ``cache/_purge.py`` or to
EXCLUDED_FROM_PURGE; a new table must be in an export section of ``services/export.py`` or in
NOT_EXPORTED. Both lists stay explicit on purpose (registry-architecture-plan.md, section 3.2).
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache._purge import _DEPENDENT_TABLES
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.services import export as export_service
from tests.databases import make_cache

pytestmark = pytest.mark.sqlite_only(
    reason="reads SQLite's catalog; the schema parity test checks Postgres has the same schema"
)

# Columns that hold an item id, named after the migrations that create them.
ITEM_ID_COLUMNS = frozenset(
    {
        "item_id",
        "from_item_id",
        "to_item_id",
        "blocker_id",
        "blocked_id",
        "parent_item_id",
        "next_id",
        "target_id",
    }
)
_ITEM_ID_SUFFIX = re.compile(r"(^|_)item_id$")

EXCLUDED_FROM_PURGE: dict[tuple[str, str], str] = {
    ("item_wikilinks", "to_item_id"): "cleared by ON DELETE SET NULL; the note still names it",
    ("automation_agent_runs", "item_id"): "forget_items: a started run stays, blanked",
    ("item_changes", "item_id"): "change history is kept on purpose after a purge",
    ("record_item_links", "item_id"): "removed by ON DELETE CASCADE from items",
    ("item_archived_at", "item_id"): "removed by ON DELETE CASCADE from items",
    ("item_numbers", "item_id"): "removed by ON DELETE CASCADE; the counter never gives it again",
    ("items", "parent_item_id"): "purge clears children's parent_item_id instead of deleting",
    ("item_recurrence_spawn", "next_id"): "the marker goes with item_id; a gone follow-up reads "
    "as closed",
    ("record_refs", "target_id"): "target_id is a record id (0036_records.sql), not an item id",
    ("comments", "target_id"): "removed by the items delete trigger in 0050_comments.sql",
    ("comment_mentions", "target_id"): "removed by the items delete trigger in 0050_comments.sql",
}

# Export section -> the tables it is read from (services/export.py, _small_sections).
EXPORT_SECTION_TABLES: dict[str, tuple[str, ...]] = {
    "items": ("items", "item_tags"),
    "projects": ("projects",),
    "tags": ("tags",),
    "dependencies": ("dependencies",),
    "links": ("item_links",),
    "old_titles": ("item_title_aliases",),
    "pinned": ("pinned_items",),
    "priorities": ("item_priorities",),
    "assignees": ("item_assignees",),
    "project_updates": ("project_updates",),
    "saved_views": ("saved_views",),
    "plans": ("item_plans",),
    "repeat_rules": ("item_recurrence",),
    "project_targets": ("project_targets",),
    "project_stars": ("project_stars",),
    "project_people": ("project_people",),
    "attachments": ("attachments",),
    "agent_rules": ("agent_rules",),
    "record_types": ("record_types",),
    "record_type_versions": ("record_type_versions",),
    "records": ("records",),
    "record_item_links": ("record_item_links",),
    "comments": ("comments",),
}

NOT_EXPORTED: dict[str, str] = {
    "managed_agents": "agents this server runs: folders and sessions on this computer",
    "agent_turns": "the turn log of those agents",
    "agent_turn_messages": "which messages each of those turns answered",
    "agent_turn_steps": "the tool steps of those turns",
    "agent_chats": "chats with the agents of this server",
    "agent_chat_members": "who is in those chats",
    "agent_chat_paused_by_you": "which of those chats the person paused",
    "agent_message_chat": "the chat, approval and notice marks of agent messages",
    "agent_chat_seen": "how far the person has read each of those chats",
    "agent_groups": "groups of agents the person made",
    "agent_group_members": "which agents are in each group",
    "agent_chat_groups": "the group each group conversation belongs to",
    "agent_chat_sessions": "each agent's session in each conversation",
    "managed_agent_status": "when a managed agent of this server entered its state",
    "credentials": "encrypted provider secrets",
    "api_keys": "key hashes and scopes of this server",
    "api_key_projects": "the project fence of this server's keys",
    "api_key_limits": "the action list of this server's keys",
    "api_key_devices": "the names of the phones using this server's keys",
    "api_key_handovers": "which of this server's keys a new key replaces on first use",
    "oauth_clients": "apps registered with this server for OAuth sign-in",
    "oauth_connections": "which of this server's keys an OAuth app acts as",
    "oauth_codes": "one-time OAuth codes of this server, as digests",
    "oauth_tokens": "OAuth tokens of this server, as digests",
    "app_settings": "server settings, some secret",
    "agents": "registered agent prefixes, tied to this server's keys",
    "agent_messages": "transient agent messaging",
    "agent_message_order": "transient agent messaging",
    "agent_message_seq": "the last sequence given to an agent message",
    "agent_message_deliveries": "transient agent messaging",
    "agent_message_hops": "transient agent messaging",
    "agent_cards": "what registered agents say they do, tied to this server's keys",
    "item_changes": "change history stays on this server",
    "idempotency_keys": "short-lived retry keys",
    "idempotent_responses": "the stored answers of those retry keys",
    "webhook_deliveries": "delivery ids kept to refuse replays",
    "sync_checkpoints": "per-source sync cursors, rebuilt by the next sync",
    "item_remote_keys": "provider keys of synced items, filled again by the next sync",
    "graph_version": "a counter for cached graph reads",
    "item_recurrence_spawn": "a marker that a completion already created its follow-up",
    "record_refs": "derived from records.data_json on every write",
    "record_search_text": "derived from records.data_json by triggers, for record search",
    "record_violations": "recomputed from records against their type",
    "record_failures": "the rejected-write log, may hold rejected payloads",
    "record_changes": "change history stays on this server, as item_changes does",
    "item_archived_at": "when an item was archived; an imported archived item starts again",
    "item_numbers": "an item's #number; an imported item is numbered again as it is stored",
    "item_number_next": "the counter numbers come from, kept by this server",
    "item_wikilinks": "derived from item bodies whenever one is stored",
    "item_mentions": "derived from item bodies whenever one is stored",
    "comment_mentions": "derived from comment bodies whenever one is stored",
    "webhooks": "where this server sends its changes, signed with a secret kept here",
    "webhook_attempts": "the outbound delivery queue and call log of this server",
    "automation_channels": "where this server's automations send, with secrets kept here",
    "automations": "a person's rules for what this server sends where",
    "record_events": "change history stays on this server, as item_changes does",
    "webhook_rules": "the conditions and record cursor of this server's webhooks",
    "automation_record_cursors": "how far this server's automations have read the record log",
    "webhook_attempt_records": "which record each of those deliveries is about",
    "automation_run_records": "which record each of those runs is about",
    "automation_runs": "the automation delivery queue and history of this server",
    "automation_agents": "which of this server's agents an automation asks",
    "automation_agent_runs": "the agent runs of this server's automations and their history",
    "automation_run_prompts": "which agent messages were those runs' prompts",
    "automation_chats": "which agent conversations those runs hold",
}

_INTERNAL_PREFIXES = ("sqlite_", "items_search")


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _schema(cache: UnifiedCache) -> dict[str, list[str]]:
    async with cache.connect() as conn:
        async with conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'") as cur:
            names = [str(r[0]) async for r in cur]
        tables: dict[str, list[str]] = {}
        for name in names:
            if name.startswith(_INTERNAL_PREFIXES) or name == "_schema_version":
                continue
            async with conn.execute(f"PRAGMA table_info('{name}')") as cur:
                tables[name] = [str(r[1]) async for r in cur]
    return tables


def _is_item_id_column(column: str) -> bool:
    return column in ITEM_ID_COLUMNS or bool(_ITEM_ID_SUFFIX.search(column))


async def test_every_item_id_column_is_purged_or_excluded(cache: UnifiedCache) -> None:
    schema = await _schema(cache)
    item_columns = {
        (table, column)
        for table, columns in schema.items()
        for column in columns
        if _is_item_id_column(column)
    }
    unplaced = item_columns - set(_DEPENDENT_TABLES) - set(EXCLUDED_FROM_PURGE)
    assert not unplaced, f"add to cache/_purge.py or EXCLUDED_FROM_PURGE: {sorted(unplaced)}"


async def test_purge_and_exclusion_lists_name_real_columns(cache: UnifiedCache) -> None:
    schema = await _schema(cache)
    named = set(_DEPENDENT_TABLES) | set(EXCLUDED_FROM_PURGE)
    assert {(t, c) for t, c in named if c not in schema.get(t, [])} == set()


def test_purge_list_and_exclusions_do_not_overlap() -> None:
    assert set(_DEPENDENT_TABLES).isdisjoint(EXCLUDED_FROM_PURGE)


def test_every_export_section_names_its_tables() -> None:
    assert set(EXPORT_SECTION_TABLES) == set(export_service.SECTIONS)


async def test_every_table_is_exported_or_excluded(cache: UnifiedCache) -> None:
    tables = set(await _schema(cache))
    exported = {t for section in EXPORT_SECTION_TABLES.values() for t in section}
    unplaced = tables - exported - set(NOT_EXPORTED)
    assert not unplaced, f"add to an export section or NOT_EXPORTED: {sorted(unplaced)}"


async def test_export_lists_name_real_tables(cache: UnifiedCache) -> None:
    tables = set(await _schema(cache))
    exported = {t for section in EXPORT_SECTION_TABLES.values() for t in section}
    assert (exported | set(NOT_EXPORTED)) - tables == set()
    assert exported.isdisjoint(NOT_EXPORTED)


async def test_purging_an_item_keeps_its_change_history(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="A", source="local", external_id=None, title="a", archived=True)
    async with cache.connect() as conn:
        await conn.execute(
            "INSERT INTO item_changes (item_id, op, actor_prefix, actor_label, at, diff) "
            "VALUES ('A', 'update', 'nm_test', 'test', '2026-12-01T00:00:00+00:00', '{}')"
        )
    deleted, _, _ = await cache.delete_archived_items(["A"])
    assert deleted == ["A"]
    sql = "SELECT op FROM item_changes WHERE item_id = 'A'"
    async with cache.connect() as conn, conn.execute(sql) as cur:
        assert [str(r[0]) async for r in cur] == ["update"]


async def test_the_export_never_contains_secret_tables(cache: UnifiedCache) -> None:
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    agg = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    await cache.upsert_item(id="I", source="local", external_id=None, title="kept")
    async with cache.connect() as conn:
        await conn.execute(
            "INSERT INTO credentials (source, key, value_encrypted, updated_at) "
            "VALUES ('github', 'token', 'SECRET-CREDENTIAL', 'now')"
        )
        await conn.execute(
            "INSERT INTO api_keys (prefix, secret_sha256, label, created_at) "
            "VALUES ('nm_SECRETPREFIX', 'SECRET-KEY-HASH', 'SECRET-KEY-LABEL', 'now')"
        )
        await conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) "
            "VALUES ('SECRET-SETTING-KEY', 'SECRET-SETTING-VALUE', 'now')"
        )
    body = b"".join([chunk async for chunk in export_service.export_chunks(agg)])
    assert b"kept" in body
    assert b"SECRET" not in body
