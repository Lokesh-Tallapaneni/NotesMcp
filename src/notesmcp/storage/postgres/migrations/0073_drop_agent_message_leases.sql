-- Migration 0073 (Postgres): one way to read an agent's inbox. receive_messages never consumes and
-- ack_messages settles; drain_messages and the leases it handed out are gone.
DROP TABLE IF EXISTS agent_message_leases;
