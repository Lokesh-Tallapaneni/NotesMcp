-- Migration 0019: switches that limit what API-key (agent) callers may change.

CREATE TABLE IF NOT EXISTS agent_rules (
    rule    TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL
);
