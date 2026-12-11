-- The whole schema as of SQLite migration 52, for a new Postgres database (PostgreSQL 16+).
-- Types: ids and ISO-8601 timestamps stay TEXT (same comparisons and sort order as SQLite),
-- 0/1 flags are INTEGER with a CHECK, JSON stays TEXT, BLOB is BYTEA, an AUTOINCREMENT key is
-- an identity column, and COLLATE NOCASE names the case-insensitive collation in functions.sql.
-- From 53 on, each schema change is a pair: storage/sqlite/migrations/NNNN_x.sql and this folder.

-- Items, projects, tags --------------------------------------------------------------------------

CREATE TABLE projects (
    id          TEXT PRIMARY KEY,
    source      TEXT NOT NULL DEFAULT 'local',
    external_id TEXT,
    parent_id   TEXT,
    name        TEXT NOT NULL,
    archived    INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (source, external_id)
);

CREATE TABLE items (
    id             TEXT PRIMARY KEY,
    source         TEXT NOT NULL,
    external_id    TEXT,
    external_url   TEXT,
    title          TEXT NOT NULL,
    body           TEXT NOT NULL DEFAULT '',
    is_task        INTEGER NOT NULL DEFAULT 0 CHECK (is_task IN (0, 1)),
    done           INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    done_at        TEXT,
    due_at         TEXT,
    snoozed_until  TEXT,
    project_id     TEXT,
    assigned_to_me INTEGER NOT NULL DEFAULT 0 CHECK (assigned_to_me IN (0, 1)),
    archived       INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    raw_payload    TEXT,
    parent_item_id TEXT,
    is_placeholder INTEGER NOT NULL DEFAULT 0 CHECK (is_placeholder IN (0, 1)),
    UNIQUE (source, external_id)
);

CREATE INDEX idx_items_created ON items (created_at DESC, id DESC);
CREATE INDEX idx_items_id_state ON items (id, is_placeholder, archived, source);
CREATE INDEX idx_items_parent ON items (parent_item_id);
CREATE INDEX idx_items_project ON items (project_id);
-- SQLite indexes julianday(snoozed_until); that shim is not immutable here, the ISO text sorts the same.
CREATE INDEX idx_items_snoozed ON items (snoozed_until);
CREATE INDEX idx_items_source_state
    ON items (source, archived, is_placeholder, assigned_to_me, done, is_task);
CREATE INDEX idx_items_state
    ON items (is_task, done, archived, is_placeholder, project_id, due_at, snoozed_until, done_at);
CREATE INDEX idx_items_task_due_order
    ON items (is_task, done, archived, is_placeholder, due_at, id);
CREATE INDEX idx_items_task_title
    ON items (is_task, done, archived, is_placeholder, project_id, title COLLATE nocase, id);
CREATE INDEX idx_items_title_nocase ON items (title COLLATE nocase);
CREATE INDEX idx_items_updated ON items (updated_at DESC, id DESC);
CREATE INDEX items_source_assigned_open ON items (source, assigned_to_me, done, archived);

CREATE TABLE tags (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE item_tags (
    item_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    tag_id  TEXT NOT NULL REFERENCES tags (id) ON DELETE CASCADE,
    origin  TEXT NOT NULL DEFAULT 'user',
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE dependencies (
    blocker_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    blocked_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    origin     TEXT NOT NULL DEFAULT 'user',
    PRIMARY KEY (blocker_id, blocked_id)
);
CREATE INDEX idx_dependencies_blocked ON dependencies (blocked_id, blocker_id);

CREATE TABLE item_links (
    from_item_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    to_item_id   TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    link_type    TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    origin       TEXT NOT NULL DEFAULT 'user',
    PRIMARY KEY (from_item_id, to_item_id, link_type)
);
CREATE INDEX idx_item_links_from ON item_links (from_item_id);
CREATE INDEX idx_item_links_to ON item_links (to_item_id);

CREATE TABLE item_remote_keys (
    source     TEXT NOT NULL,
    remote_key TEXT NOT NULL,
    item_id    TEXT NOT NULL UNIQUE REFERENCES items (id) ON DELETE CASCADE,
    PRIMARY KEY (source, remote_key)
);

CREATE TABLE item_assignees (
    item_id  TEXT PRIMARY KEY,
    assignee TEXT NOT NULL,
    set_at   TEXT NOT NULL
);
CREATE INDEX idx_item_assignees_name ON item_assignees (assignee COLLATE nocase);
CREATE INDEX idx_item_assignees_set_at ON item_assignees (set_at);

CREATE TABLE item_mentions (
    item_id   TEXT NOT NULL,
    person_id TEXT NOT NULL,
    PRIMARY KEY (item_id, person_id)
);
CREATE INDEX idx_item_mentions_person ON item_mentions (person_id);

CREATE TABLE item_plans (
    item_id   TEXT PRIMARY KEY,
    plan_date TEXT NOT NULL,
    evening   INTEGER NOT NULL DEFAULT 0 CHECK (evening IN (0, 1)),
    set_at    TEXT NOT NULL
);
CREATE INDEX idx_item_plans_date ON item_plans (plan_date);

CREATE TABLE item_priorities (
    item_id TEXT PRIMARY KEY,
    level   TEXT NOT NULL CHECK (level IN ('urgent', 'high', 'medium', 'low')),
    set_at  TEXT NOT NULL
);

CREATE TABLE item_recurrence (
    item_id TEXT PRIMARY KEY,
    rule    TEXT NOT NULL,
    set_at  TEXT NOT NULL
);

CREATE TABLE item_recurrence_spawn (
    item_id TEXT PRIMARY KEY,
    next_id TEXT NOT NULL,
    at      TEXT NOT NULL
);

CREATE TABLE pinned_items (
    item_id   TEXT PRIMARY KEY,
    pinned_at TEXT NOT NULL
);

CREATE TABLE attachments (
    id           TEXT PRIMARY KEY,
    item_id      TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'local',
    external_id  TEXT,
    file_name    TEXT NOT NULL,
    mime_type    TEXT NOT NULL,
    size_bytes   BIGINT NOT NULL,
    upstream_url TEXT,
    stored_name  TEXT,
    added_by     TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX idx_attachments_item ON attachments (item_id, created_at);

-- Change log, review, idempotency ----------------------------------------------------------------

CREATE TABLE item_changes (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id      TEXT NOT NULL,
    op           TEXT NOT NULL,
    actor_prefix TEXT NOT NULL,
    actor_label  TEXT NOT NULL,
    request_id   TEXT,
    at           TEXT NOT NULL,
    diff         TEXT,
    reviewed_at  TEXT,
    review_state TEXT,
    by_agent     INTEGER NOT NULL DEFAULT 0 CHECK (by_agent IN (0, 1))
);
CREATE INDEX idx_item_changes_actor ON item_changes (actor_prefix, id);
CREATE INDEX idx_item_changes_at ON item_changes (at);
CREATE INDEX idx_item_changes_item ON item_changes (item_id, id DESC);
CREATE INDEX idx_item_changes_review ON item_changes (reviewed_at, id DESC);

CREATE TABLE idempotency_keys (
    kind         TEXT NOT NULL,
    key          TEXT NOT NULL,
    target_id    TEXT NOT NULL,
    request_hash TEXT,
    created_at   TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);
CREATE INDEX idx_idempotency_keys_created ON idempotency_keys (created_at);

CREATE TABLE idempotent_responses (
    kind     TEXT NOT NULL,
    key      TEXT NOT NULL,
    response TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);

-- One counter the relationship graph cache keys on; every item or dependency change bumps it.
CREATE TABLE graph_version (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    n  BIGINT NOT NULL
);
INSERT INTO graph_version (id, n) VALUES (1, 0);

-- Projects: people, targets, updates ---------------------------------------------------------------

CREATE TABLE project_people (
    project_id   TEXT NOT NULL,
    person_id    TEXT NOT NULL,
    display_name TEXT NOT NULL,
    detail       TEXT,
    native_id    TEXT,
    origin       TEXT NOT NULL CHECK (origin IN ('source', 'local')),
    refreshed_at TEXT NOT NULL,
    PRIMARY KEY (project_id, person_id)
);

CREATE TABLE project_targets (
    project_id TEXT PRIMARY KEY,
    target_at  TEXT NOT NULL
);

CREATE TABLE project_updates (
    id         TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    author     TEXT NOT NULL,
    body       TEXT NOT NULL,
    health     TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_project_updates_project ON project_updates (project_id, created_at);

-- Records ----------------------------------------------------------------------------------------

CREATE TABLE record_types (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    name           TEXT NOT NULL,
    purpose        TEXT NOT NULL DEFAULT '',
    schema_json    TEXT NOT NULL,
    summary_fields TEXT NOT NULL DEFAULT '[]',
    key_fields     TEXT NOT NULL DEFAULT '[]',
    mode           TEXT NOT NULL CHECK (mode IN ('report', 'enforce')),
    version        INTEGER NOT NULL DEFAULT 1,
    archived       INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    created_by     TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_record_types_name ON record_types (project_id, name COLLATE nocase)
    WHERE archived = 0;

CREATE TABLE record_type_versions (
    type_id     TEXT NOT NULL REFERENCES record_types (id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    schema_json TEXT NOT NULL,
    summary     TEXT NOT NULL,
    author      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (type_id, version)
);

CREATE TABLE records (
    id                TEXT PRIMARY KEY,
    type_id           TEXT NOT NULL REFERENCES record_types (id),
    project_id        TEXT NOT NULL,
    data_json         TEXT NOT NULL,
    key_norm          TEXT,
    archived          INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    validated_version INTEGER NOT NULL,
    created_by        TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_records_key ON records (type_id, key_norm) WHERE key_norm IS NOT NULL;
CREATE INDEX idx_records_project ON records (project_id, archived, type_id);
CREATE INDEX idx_records_type ON records (type_id, archived, created_at);

CREATE TABLE record_refs (
    record_id TEXT NOT NULL REFERENCES records (id) ON DELETE CASCADE,
    field     TEXT NOT NULL,
    target_id TEXT NOT NULL,
    PRIMARY KEY (record_id, field, target_id)
);
CREATE INDEX idx_record_refs_target ON record_refs (target_id);

CREATE TABLE record_item_links (
    record_id  TEXT NOT NULL REFERENCES records (id) ON DELETE CASCADE,
    item_id    TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    link_type  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (record_id, item_id, link_type)
);
CREATE INDEX idx_record_item_links_item ON record_item_links (item_id);

CREATE TABLE record_violations (
    record_id   TEXT PRIMARY KEY REFERENCES records (id) ON DELETE CASCADE,
    type_id     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    errors_json TEXT NOT NULL,
    detected_at TEXT NOT NULL
);
CREATE INDEX idx_record_violations_type ON record_violations (type_id);

CREATE TABLE record_failures (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL,
    type_name    TEXT NOT NULL,
    signature    TEXT NOT NULL,
    author       TEXT NOT NULL,
    actor_kind   TEXT NOT NULL,
    errors_json  TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    count        INTEGER NOT NULL DEFAULT 1,
    first_at     TEXT NOT NULL,
    last_at      TEXT NOT NULL
);
CREATE INDEX idx_record_failures_recent ON record_failures (project_id, last_at);
CREATE UNIQUE INDEX idx_record_failures_same
    ON record_failures (project_id, type_name, signature, author);

-- Comments ---------------------------------------------------------------------------------------

CREATE TABLE comments (
    id            TEXT PRIMARY KEY,
    target_kind   TEXT NOT NULL CHECK (target_kind IN ('item', 'record')),
    target_id     TEXT NOT NULL,
    author_prefix TEXT NOT NULL,
    author_label  TEXT NOT NULL,
    author_kind   TEXT NOT NULL,
    body          TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    edited        INTEGER NOT NULL DEFAULT 0 CHECK (edited IN (0, 1)),
    deleted_at    TEXT
);
CREATE INDEX idx_comments_target ON comments (target_kind, target_id, created_at);

CREATE TABLE comment_mentions (
    comment_id  TEXT NOT NULL,
    target_kind TEXT NOT NULL,
    target_id   TEXT NOT NULL,
    person_id   TEXT NOT NULL,
    PRIMARY KEY (comment_id, person_id)
);
CREATE INDEX idx_comment_mentions_person ON comment_mentions (person_id);
CREATE INDEX idx_comment_mentions_target ON comment_mentions (target_kind, target_id);

-- Keys, credentials, settings --------------------------------------------------------------------

CREATE TABLE api_keys (
    prefix        TEXT NOT NULL PRIMARY KEY,
    secret_sha256 BYTEA NOT NULL,
    label         TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    last_used_at  TEXT,
    revoked_at    TEXT,
    scope         TEXT NOT NULL DEFAULT 'admin',
    expires_at    TEXT,
    kind          TEXT NOT NULL DEFAULT 'agent' CHECK (kind IN ('agent', 'person'))
);
CREATE INDEX idx_api_keys_revoked ON api_keys (revoked_at) WHERE revoked_at IS NULL;

CREATE TABLE api_key_limits (
    key_prefix TEXT NOT NULL PRIMARY KEY REFERENCES api_keys (prefix) ON DELETE CASCADE,
    actions    TEXT,
    fenced     INTEGER NOT NULL DEFAULT 0 CHECK (fenced IN (0, 1))
);

CREATE TABLE api_key_projects (
    key_prefix TEXT NOT NULL REFERENCES api_keys (prefix) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    access     TEXT NOT NULL CHECK (access IN ('read', 'write')),
    PRIMARY KEY (key_prefix, project_id)
);

CREATE TABLE credentials (
    source          TEXT NOT NULL,
    key             TEXT NOT NULL,
    value_encrypted BYTEA NOT NULL,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (source, key)
);

CREATE TABLE app_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE saved_views (
    id         TEXT PRIMARY KEY,
    scope      TEXT NOT NULL DEFAULT 'tasks',
    name       TEXT NOT NULL,
    state      TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- SQLite's UNIQUE (scope, name COLLATE NOCASE).
CREATE UNIQUE INDEX saved_views_scope_name ON saved_views (scope, name COLLATE nocase);
CREATE INDEX idx_saved_views_scope ON saved_views (scope);

CREATE TABLE sync_checkpoints (
    key        TEXT PRIMARY KEY,
    checkpoint TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Agents -----------------------------------------------------------------------------------------

CREATE TABLE agents (
    prefix        TEXT PRIMARY KEY,
    display_name  TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL
);

CREATE TABLE agent_messages (
    id          TEXT PRIMARY KEY,
    from_prefix TEXT NOT NULL,
    to_prefix   TEXT NOT NULL,
    reply_to    TEXT,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    acked_at    TEXT
);
CREATE INDEX idx_agent_messages_acked_age ON agent_messages (created_at)
    WHERE acked_at IS NOT NULL;
CREATE INDEX idx_agent_messages_inbox ON agent_messages (to_prefix, id);
CREATE INDEX idx_agent_messages_thread ON agent_messages (to_prefix, from_prefix, id);
CREATE INDEX idx_agent_messages_unacked ON agent_messages (to_prefix, acked_at)
    WHERE acked_at IS NULL;

CREATE TABLE agent_message_order (
    message_id TEXT PRIMARY KEY REFERENCES agent_messages (id) ON DELETE CASCADE,
    seq        BIGINT NOT NULL UNIQUE
);

CREATE TABLE agent_rules (
    rule    TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
);

-- Webhooks (inbound dedupe, outbound delivery) -----------------------------------------------------

CREATE TABLE webhook_deliveries (
    source      TEXT NOT NULL,
    delivery_id TEXT NOT NULL,
    seen_at     TEXT NOT NULL,
    PRIMARY KEY (source, delivery_id)
);
CREATE INDEX idx_webhook_deliveries_seen ON webhook_deliveries (seen_at);

CREATE TABLE webhooks (
    id                   TEXT PRIMARY KEY,
    url                  TEXT NOT NULL,
    events               TEXT NOT NULL,
    project_id           TEXT REFERENCES projects (id) ON DELETE CASCADE,
    enabled              INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    disabled_reason      TEXT,
    cursor               BIGINT NOT NULL DEFAULT 0,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_delivered_at    TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE webhook_attempts (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    webhook_id       TEXT NOT NULL REFERENCES webhooks (id) ON DELETE CASCADE,
    delivery_id      TEXT NOT NULL,
    event            TEXT NOT NULL,
    payload          TEXT NOT NULL,
    attempt          INTEGER NOT NULL DEFAULT 0,
    next_at          TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'failed')),
    response_code    INTEGER,
    response_excerpt TEXT,
    duration_ms      INTEGER,
    at               TEXT
);
CREATE INDEX idx_webhook_attempts_due ON webhook_attempts (status, next_at);
CREATE INDEX idx_webhook_attempts_hook ON webhook_attempts (webhook_id, id);

-- Triggers ---------------------------------------------------------------------------------------
-- Row-level, as on SQLite: a statement that touches no row bumps nothing.

CREATE FUNCTION graph_version_bump() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE graph_version SET n = n + 1;
  RETURN NULL;
END $$;

CREATE TRIGGER graph_version_items_ai AFTER INSERT ON items
  FOR EACH ROW EXECUTE FUNCTION graph_version_bump();
CREATE TRIGGER graph_version_items_ad AFTER DELETE ON items
  FOR EACH ROW EXECUTE FUNCTION graph_version_bump();
CREATE TRIGGER graph_version_items_au
  AFTER UPDATE OF id, source, external_id, external_url, title, done, due_at, archived,
                  parent_item_id, is_placeholder, is_task, project_id ON items
  FOR EACH ROW EXECUTE FUNCTION graph_version_bump();
CREATE TRIGGER graph_version_dependencies_ai AFTER INSERT ON dependencies
  FOR EACH ROW EXECUTE FUNCTION graph_version_bump();
CREATE TRIGGER graph_version_dependencies_ad AFTER DELETE ON dependencies
  FOR EACH ROW EXECUTE FUNCTION graph_version_bump();

-- A comment points at an item or a record by kind and id, so no foreign key can cascade it.
CREATE FUNCTION comments_drop_for_target() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  DELETE FROM comment_mentions WHERE target_kind = TG_ARGV[0] AND target_id = OLD.id;
  DELETE FROM comments WHERE target_kind = TG_ARGV[0] AND target_id = OLD.id;
  RETURN NULL;
END $$;

CREATE TRIGGER comments_items_ad AFTER DELETE ON items
  FOR EACH ROW EXECUTE FUNCTION comments_drop_for_target('item');
CREATE TRIGGER comments_records_ad AFTER DELETE ON records
  FOR EACH ROW EXECUTE FUNCTION comments_drop_for_target('record');

-- Search -----------------------------------------------------------------------------------------
-- One weighted document per item: A title and ids, B tags, C body, D project and provider fields.
-- Each text is indexed stemmed (english) and as typed (simple); see storage/postgres/search.py.

CREATE TABLE items_search (
    item_id TEXT PRIMARY KEY REFERENCES items (id) ON DELETE CASCADE,
    doc     tsvector NOT NULL
);
CREATE INDEX items_search_doc ON items_search USING GIN (doc);

-- Words split where a search splits them (cache/_search.py: letters and digits only), so
-- "dana@example.com" is three words here too, not one email token.
CREATE FUNCTION items_search_words(value text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT regexp_replace(COALESCE(value, ''), '[^[:alnum:]]+', ' ', 'g')
$$;

CREATE FUNCTION items_search_both(value text) RETURNS tsvector
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT to_tsvector('english', items_search_words(value))
      || to_tsvector('simple', items_search_words(value))
$$;

CREATE FUNCTION items_search_document(i items) RETURNS tsvector
LANGUAGE sql STABLE PARALLEL SAFE AS $$
  SELECT
    setweight(items_search_both(i.title), 'A')
    || setweight(to_tsvector('simple', items_search_words(
         CASE WHEN i.source = 'local' THEN '' ELSE COALESCE(i.external_id, '') END
         || ' ' || i.source)), 'A')
    || setweight(items_search_both(
         (SELECT string_agg(t.name, ' ') FROM item_tags it JOIN tags t ON t.id = it.tag_id
          WHERE it.item_id = i.id)), 'B')
    || setweight(items_search_both(i.body), 'C')
    || setweight(items_search_both(
         COALESCE((SELECT p.name FROM projects p WHERE p.id = i.project_id), '') || ' ' ||
         CASE WHEN i.raw_payload IS JSON OBJECT THEN concat_ws(' ',
           i.raw_payload::jsonb ->> 'state',
           i.raw_payload::jsonb ->> 'work_item_type',
           i.raw_payload::jsonb #>> '{assignee,displayName}',
           i.raw_payload::jsonb #>> '{assignee,uniqueName}')
         ELSE '' END), 'D')
$$;

-- Index one item again; an item already deleted (a cascade from items) leaves nothing behind.
CREATE FUNCTION items_search_refresh(p_item_id text) RETURNS void
LANGUAGE sql AS $$
  INSERT INTO items_search (item_id, doc)
  SELECT i.id, items_search_document(i) FROM items i WHERE i.id = p_item_id
  ON CONFLICT (item_id) DO UPDATE SET doc = EXCLUDED.doc
$$;

CREATE FUNCTION items_search_item_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM items_search_refresh(NEW.id);
  RETURN NULL;
END $$;

CREATE FUNCTION items_search_tag_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM items_search_refresh(CASE WHEN TG_OP = 'DELETE' THEN OLD.item_id ELSE NEW.item_id END);
  RETURN NULL;
END $$;

CREATE FUNCTION items_search_project_renamed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO items_search (item_id, doc)
  SELECT i.id, items_search_document(i) FROM items i WHERE i.project_id = NEW.id
  ON CONFLICT (item_id) DO UPDATE SET doc = EXCLUDED.doc;
  RETURN NULL;
END $$;

-- The same events as SQLite's items_search_* triggers; a deleted item's row goes with its FK.
CREATE TRIGGER items_search_ai AFTER INSERT ON items
  FOR EACH ROW EXECUTE FUNCTION items_search_item_changed();
CREATE TRIGGER items_search_au
  AFTER UPDATE OF title, body, source, external_id, project_id, raw_payload ON items
  FOR EACH ROW EXECUTE FUNCTION items_search_item_changed();
CREATE TRIGGER items_search_tag_ai AFTER INSERT ON item_tags
  FOR EACH ROW EXECUTE FUNCTION items_search_tag_changed();
CREATE TRIGGER items_search_tag_ad AFTER DELETE ON item_tags
  FOR EACH ROW EXECUTE FUNCTION items_search_tag_changed();
CREATE TRIGGER items_search_project_au AFTER UPDATE OF name ON projects
  FOR EACH ROW EXECUTE FUNCTION items_search_project_renamed();
