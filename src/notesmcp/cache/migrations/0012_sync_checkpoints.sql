-- Migration 0012: resumable sync checkpoints.
--
-- A source records how far it has ingested (the newest updated/changed timestamp it has stored),
-- so the next run asks the provider only for newer items and a run that hit its item or time cap
-- continues where it stopped instead of starting over. One row per source (or per repo/database).

CREATE TABLE IF NOT EXISTS sync_checkpoints (
  key        TEXT PRIMARY KEY,
  checkpoint TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
