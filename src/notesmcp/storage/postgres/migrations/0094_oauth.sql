-- Migration 0094 (Postgres): apps connected through OAuth sign-in. A connection is backed by an agent key
-- (api_keys), so its scope, projects and actions are that key's. Codes, tokens and client secrets
-- are kept as SHA-256 digests only.
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id     TEXT PRIMARY KEY,
    client_name   TEXT,
    redirect_uris TEXT NOT NULL,
    secret_digest TEXT,
    scopes        TEXT NOT NULL,
    grant_types   TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_connections (
    id         TEXT PRIMARY KEY,
    key_prefix TEXT NOT NULL UNIQUE REFERENCES api_keys(prefix) ON DELETE CASCADE,
    client_id  TEXT NOT NULL REFERENCES oauth_clients(client_id) ON DELETE CASCADE,
    redirect_uri TEXT NOT NULL,
    resource   TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_oauth_connections_client ON oauth_connections (client_id);
CREATE TABLE IF NOT EXISTS oauth_codes (
    digest         TEXT PRIMARY KEY,
    connection_id  TEXT NOT NULL REFERENCES oauth_connections(id) ON DELETE CASCADE,
    client_id      TEXT NOT NULL,
    redirect_uri   TEXT NOT NULL,
    code_challenge TEXT NOT NULL,
    scopes         TEXT NOT NULL,
    resource       TEXT NOT NULL,
    expires_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_oauth_codes_connection ON oauth_codes (connection_id);
CREATE TABLE IF NOT EXISTS oauth_tokens (
    digest            TEXT PRIMARY KEY,
    kind              TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    access_digest     TEXT NOT NULL,
    refresh_digest    TEXT,
    connection_id     TEXT NOT NULL REFERENCES oauth_connections(id) ON DELETE CASCADE,
    client_id         TEXT NOT NULL,
    family_id         TEXT NOT NULL,
    scopes            TEXT NOT NULL,
    resource          TEXT NOT NULL,
    access_expires_at TEXT NOT NULL,
    expires_at        TEXT NOT NULL,
    spent_at          TEXT
);
CREATE INDEX IF NOT EXISTS idx_oauth_tokens_connection ON oauth_tokens (connection_id);
CREATE INDEX IF NOT EXISTS idx_oauth_tokens_family ON oauth_tokens (family_id);
CREATE INDEX IF NOT EXISTS idx_oauth_tokens_expiry ON oauth_tokens (expires_at);
