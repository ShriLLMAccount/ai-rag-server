-- RC5: coding agent runs, repository map and project memory.

-- kind: user | agent_copy. A run owns hidden projects of kind 'agent_copy' (its working copy and its test copy), so that
-- patches and sandbox executions work on them unchanged. They are never listed and go away with their parent.
ALTER TABLE projects ADD COLUMN kind TEXT NOT NULL DEFAULT 'user';
ALTER TABLE projects ADD COLUMN parent_id TEXT REFERENCES projects(id) ON DELETE CASCADE;
CREATE INDEX idx_projects_parent ON projects(parent_id);

-- One coding task. ``state`` is changed only by agent/states.py (compare-and-swap on state and rev).
CREATE TABLE agent_runs (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    copy_id TEXT,                               -- working copy, written only by approved patches
    test_copy_id TEXT,                          -- made afresh before every execution
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    classification TEXT NOT NULL,
    state TEXT NOT NULL,
    rev INTEGER NOT NULL DEFAULT 0,
    return_state TEXT,                          -- where PAUSED and BLOCKED go back to
    reason_code TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    pause_requested INTEGER NOT NULL DEFAULT 0,
    item_id TEXT,                               -- current work item
    request_text TEXT NOT NULL,                 -- as typed, never changed
    spec_text TEXT NOT NULL DEFAULT '',         -- imported specification, verbatim
    spec_sha256 TEXT NOT NULL DEFAULT '',
    options_json TEXT NOT NULL DEFAULT '{}',
    budget_json TEXT NOT NULL,
    usage_json TEXT NOT NULL DEFAULT '{}',
    plan_json TEXT NOT NULL DEFAULT '{}',
    baseline_json TEXT NOT NULL DEFAULT '{}',   -- test result before any change
    result_json TEXT NOT NULL DEFAULT '{}',
    work_json TEXT NOT NULL DEFAULT '{}',       -- what the application is in the middle of (survives a restart)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL
);
CREATE INDEX idx_agent_runs_owner ON agent_runs(owner_id, updated_at);
CREATE INDEX idx_agent_runs_project ON agent_runs(project_id, updated_at);
CREATE INDEX idx_agent_runs_state ON agent_runs(state);

-- The project's files when the working copy was made. ``copied`` = 0: left out (credentials, caches, too large).
CREATE TABLE agent_base_files (
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    copied INTEGER NOT NULL DEFAULT 1,
    note TEXT NOT NULL DEFAULT '',
    content TEXT,                               -- original text, kept from the first change of the file on
    result TEXT,                                -- text at the end of the run, when the working copy is removed
    PRIMARY KEY (run_id, path)
) WITHOUT ROWID;

-- status: pending | active | verified | unverified | failed | skipped
CREATE TABLE agent_items (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    key TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'implementer',
    files_json TEXT NOT NULL DEFAULT '[]',
    depends_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    repairs INTEGER NOT NULL DEFAULT 0,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_agent_items_run ON agent_items(run_id, seq);

-- What has to be true at the end. source: user | model. status: open | confirmed | tested | not_met
CREATE TABLE agent_criteria (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    evidence TEXT NOT NULL DEFAULT ''
);
CREATE INDEX idx_agent_criteria_run ON agent_criteria(run_id, seq);

-- kind: assumption | question | decision | failed_attempt | blocker | claim | finding. source: user | model | app
CREATE TABLE agent_notes (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    item_id TEXT,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    text TEXT NOT NULL,
    data_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'open',
    answer TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_agent_notes_run ON agent_notes(run_id, created_at);

-- Everything that was started. kind: model | tool | apply | execute | copy | review
-- status: running | done | failed | interrupted | cancelled. A step is written before the work starts.
CREATE TABLE agent_steps (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    item_id TEXT,
    seq INTEGER NOT NULL,
    phase TEXT NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT '',
    provider_id TEXT,
    model TEXT,
    routing TEXT NOT NULL DEFAULT '',
    subject_id TEXT,                            -- patch or execution
    est_prompt_tokens INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER,                      -- NULL: the provider reported nothing
    completion_tokens INTEGER,
    context_json TEXT NOT NULL DEFAULT '{}',    -- what the request contained and what was left out
    output_text TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    started_at REAL NOT NULL,
    finished_at REAL
);
CREATE INDEX idx_agent_steps_run ON agent_steps(run_id, seq);
CREATE INDEX idx_agent_steps_status ON agent_steps(status);

CREATE TABLE agent_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    at REAL NOT NULL,
    type TEXT NOT NULL,
    from_state TEXT,
    to_state TEXT,
    actor TEXT NOT NULL DEFAULT 'app',
    message TEXT NOT NULL DEFAULT '',
    data_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_agent_events_run ON agent_events(run_id, id);

-- kind: plan | patch | execution | final. status: pending | approved | rejected | superseded
-- ``digest`` names exactly what was shown; a decision is refused if the subject no longer has it.
CREATE TABLE agent_approvals (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    item_id TEXT,
    kind TEXT NOT NULL,
    subject_id TEXT,
    digest TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    data_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    decided_by TEXT,
    decided_at REAL,
    created_at REAL NOT NULL
);
CREATE INDEX idx_agent_approvals_run ON agent_approvals(run_id, created_at);
CREATE UNIQUE INDEX idx_agent_approvals_one_pending ON agent_approvals(run_id) WHERE status = 'pending';

-- Repository map ---------------------------------------------------------------------------------------------------
-- method: ast (parsed) | heuristic (patterns) | none
CREATE TABLE repo_files (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    lines INTEGER NOT NULL DEFAULT 0,
    language TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'source',        -- source | test | docs | config | other
    method TEXT NOT NULL DEFAULT 'none',
    error TEXT NOT NULL DEFAULT '',
    imports_json TEXT NOT NULL DEFAULT '[]',
    words TEXT NOT NULL DEFAULT '',             -- distinct identifier parts, for ranking
    updated_at REAL NOT NULL,
    PRIMARY KEY (project_id, path)
) WITHOUT ROWID;

CREATE TABLE repo_symbols (
    id INTEGER PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    name TEXT NOT NULL,
    qualname TEXT NOT NULL,
    kind TEXT NOT NULL,                         -- function | class | method | constant | key | heading ...
    line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    signature TEXT NOT NULL DEFAULT '',
    doc TEXT NOT NULL DEFAULT ''
);
CREATE INDEX idx_repo_symbols_file ON repo_symbols(project_id, path);
CREATE INDEX idx_repo_symbols_name ON repo_symbols(project_id, name);

-- Names that a file uses (calls, attribute access, raised exceptions), for "who calls this".
CREATE TABLE repo_refs (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    name TEXT NOT NULL,
    line INTEGER NOT NULL,
    within TEXT NOT NULL DEFAULT ''
);
CREATE INDEX idx_repo_refs_file ON repo_refs(project_id, path);
CREATE INDEX idx_repo_refs_name ON repo_refs(project_id, name);

-- Project memory ---------------------------------------------------------------------------------------------------
-- provenance: user | verified | observed | suggested | assumed. Only 'user' and 'verified' are used as facts.
-- status: active | stale | retired
CREATE TABLE project_memory (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    provenance TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    run_id TEXT,
    source_path TEXT NOT NULL DEFAULT '',
    source_sha256 TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_project_memory_project ON project_memory(project_id, status, kind);
