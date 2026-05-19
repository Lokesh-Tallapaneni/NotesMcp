ALTER TABLE gh_projects ADD COLUMN parent_id TEXT REFERENCES gh_projects(id) ON DELETE SET NULL;
