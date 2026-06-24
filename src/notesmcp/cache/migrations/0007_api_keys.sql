-- API keys for header-authenticated access to /api/* routes.
-- The plaintext secret is never stored; only its SHA-256 hash.
CREATE TABLE IF NOT EXISTS api_keys (
  prefix TEXT NOT NULL PRIMARY KEY,
  secret_sha256 BLOB NOT NULL,
  label TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_api_keys_revoked
  ON api_keys (revoked_at) WHERE revoked_at IS NULL;
