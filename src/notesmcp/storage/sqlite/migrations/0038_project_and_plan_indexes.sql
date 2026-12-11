-- Migration 0038: lookups by project and by plan day search an index instead of scanning the table.
--
-- Items of a project, the active record count per type in a project, and plans up to a day each
-- read every row of their table before this.

CREATE INDEX IF NOT EXISTS idx_items_project ON items(project_id);
CREATE INDEX IF NOT EXISTS idx_records_project ON records(project_id, archived, type_id);
CREATE INDEX IF NOT EXISTS idx_item_plans_date ON item_plans(plan_date);
