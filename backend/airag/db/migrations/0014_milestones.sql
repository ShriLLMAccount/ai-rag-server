-- A long specification that is carried out in several runs of the agent, milestone by milestone, over days.
-- The text is kept word for word; the milestones are copies of its parts, which the owner may correct.
CREATE TABLE roadmaps (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    general TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_roadmaps_project ON roadmaps(project_id, created_at);

-- status: open | done | skipped. Only the owner sets it. What the runs have shown is computed, never stored here.
CREATE TABLE roadmap_parts (
    id TEXT PRIMARY KEY,
    roadmap_id TEXT NOT NULL REFERENCES roadmaps(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    line INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    note TEXT NOT NULL DEFAULT '',
    decided_at REAL,
    changed_at REAL,
    UNIQUE (roadmap_id, seq)
);

-- The milestone that a run works on.
ALTER TABLE agent_runs ADD COLUMN part_id TEXT;
CREATE INDEX idx_agent_runs_part ON agent_runs(part_id) WHERE part_id IS NOT NULL;
