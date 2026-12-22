-- Migration 0069 (Postgres): the "ask" permission mode (a tool call the mode does not settle
-- goes to the person in the chat).
ALTER TABLE managed_agents DROP CONSTRAINT IF EXISTS managed_agents_permission_mode_check;
ALTER TABLE managed_agents ADD CONSTRAINT managed_agents_permission_mode_check
    CHECK (permission_mode IN ('read-only', 'edit', 'ask', 'full'));
