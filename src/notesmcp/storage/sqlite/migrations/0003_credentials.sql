CREATE TABLE IF NOT EXISTS credentials (
  source TEXT NOT NULL,
  key TEXT NOT NULL,
  value_encrypted BLOB NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (source, key)
);
