-- Migration 0063 (Postgres): each drain leases its messages under a token of its own, and only that token
-- (or ack_through inside the same batch) acks them, so a retried drain never settles a batch
-- nobody saw. Leases last minutes, so the table is rebuilt; this also lets it run again.
DROP TABLE IF EXISTS agent_message_leases;
CREATE TABLE agent_message_leases (
    message_id   TEXT PRIMARY KEY REFERENCES agent_messages(id) ON DELETE CASCADE,
    lease_id     TEXT NOT NULL,
    leased_until TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS agent_message_leases_lease ON agent_message_leases (lease_id);
