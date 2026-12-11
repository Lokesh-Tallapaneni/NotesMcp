-- Migration 0027: a local-only "plan for" day per task, separate from its deadline.

CREATE TABLE IF NOT EXISTS item_plans (
    item_id   TEXT PRIMARY KEY,
    plan_date TEXT NOT NULL,
    evening   INTEGER NOT NULL DEFAULT 0 CHECK (evening IN (0, 1)),
    set_at    TEXT NOT NULL
);
