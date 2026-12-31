-- Evaluations: tests of the application itself (kind app) and measurements of answers (kind quality). What a quality run asks and indexes is kept
-- in a directory of its own, never among the projects and conversations of the users.
CREATE TABLE evaluations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    -- app | simulated | local | external: what the numbers can be evidence of
    evidence TEXT NOT NULL,
    dataset_json TEXT NOT NULL DEFAULT '{}',
    config_json TEXT NOT NULL DEFAULT '{}',
    environment_json TEXT NOT NULL DEFAULT '{}',
    -- queued | running | waiting (code of a model waits for the approval to be run) | paused | cancelled | completed
    status TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    summary_json TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL
);
CREATE INDEX idx_evaluations_owner ON evaluations(owner_id, created_at DESC);
CREATE TABLE evaluation_items (
    id INTEGER PRIMARY KEY,
    evaluation_id TEXT NOT NULL REFERENCES evaluations(id) ON DELETE CASCADE,
    case_id TEXT NOT NULL,
    repetition INTEGER NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    difficulty TEXT NOT NULL DEFAULT '',
    -- pending | running | done | error | uncertain (sent to a cloud provider, and nobody knows what became of it)
    status TEXT NOT NULL DEFAULT 'pending',
    outcome TEXT NOT NULL DEFAULT '',
    human_outcome TEXT NOT NULL DEFAULT '',
    human_note TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}',
    started_at REAL,
    finished_at REAL,
    UNIQUE(evaluation_id, case_id, repetition)
);
