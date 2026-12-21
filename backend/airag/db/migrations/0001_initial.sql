-- 0001_initial: core schema for ai-rag-server.
-- Timestamps are UNIX epoch seconds (REAL). JSON columns end in _json.

-- Users and sessions ----------------------------------------------------------
CREATE TABLE users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    disabled INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    client_ip TEXT,
    user_agent TEXT
);
CREATE INDEX idx_sessions_user ON sessions(user_id);

-- Projects ---------------------------------------------------------------------
-- classification: public | private | sensitive | local_only
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    classification TEXT NOT NULL DEFAULT 'private',
    settings_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_projects_owner ON projects(owner_id);

-- Conversations ------------------------------------------------------------------
CREATE TABLE conversations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    mode TEXT NOT NULL DEFAULT 'chat',
    title TEXT NOT NULL DEFAULT 'New conversation',
    classification TEXT NOT NULL DEFAULT 'private',
    system_prompt TEXT NOT NULL DEFAULT '',
    provider_id TEXT,
    model TEXT,
    settings_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_conversations_owner ON conversations(owner_id, updated_at);
CREATE INDEX idx_conversations_project ON conversations(project_id);

-- status: complete | streaming | interrupted | error | cancelled
CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'complete',
    provider_id TEXT,
    model TEXT,
    routing_json TEXT NOT NULL DEFAULT '{}',
    citations_json TEXT NOT NULL DEFAULT '[]',
    attachments_json TEXT NOT NULL DEFAULT '[]',
    usage_json TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX idx_messages_conversation ON messages(conversation_id, created_at);
CREATE INDEX idx_messages_status ON messages(status);

-- Uploaded files (attachments and project documents) ----------------------------
CREATE TABLE files (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL DEFAULT 'application/octet-stream',
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    storage_name TEXT NOT NULL,
    classification TEXT NOT NULL DEFAULT 'private',
    kind TEXT NOT NULL DEFAULT 'document',
    created_at REAL NOT NULL
);
CREATE INDEX idx_files_project ON files(project_id);
CREATE INDEX idx_files_conversation ON files(conversation_id);

-- Retrieval ----------------------------------------------------------------------
-- source: upload | workspace
-- status: pending | indexed | skipped | error
CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    path TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    mime TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    size INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT NOT NULL DEFAULT '',
    mtime REAL NOT NULL DEFAULT 0,
    classification TEXT NOT NULL DEFAULT 'private',
    status TEXT NOT NULL DEFAULT 'pending',
    error TEXT,
    index_version INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    redactions INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(project_id, source, source_ref)
);
CREATE INDEX idx_documents_project ON documents(project_id, status);

CREATE TABLE chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    path TEXT NOT NULL,
    text TEXT NOT NULL,
    start_line INTEGER,
    end_line INTEGER,
    symbol TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'text',
    token_estimate INTEGER NOT NULL DEFAULT 0,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_chunks_document ON chunks(document_id);
CREATE INDEX idx_chunks_project ON chunks(project_id);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
    text, path, symbol,
    content='chunks', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2 tokenchars ''_'''
);

CREATE TRIGGER chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text, path, symbol) VALUES (new.id, new.text, new.path, new.symbol);
END;
CREATE TRIGGER chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text, path, symbol) VALUES ('delete', old.id, old.text, old.path, old.symbol);
END;
CREATE TRIGGER chunks_au AFTER UPDATE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text, path, symbol) VALUES ('delete', old.id, old.text, old.path, old.symbol);
    INSERT INTO chunks_fts(rowid, text, path, symbol) VALUES (new.id, new.text, new.path, new.symbol);
END;

CREATE TABLE embeddings (
    chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL,
    model_key TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL
);
CREATE INDEX idx_embeddings_project ON embeddings(project_id, model_key);

-- status: idle | indexing | error | interrupted
CREATE TABLE index_state (
    project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    version INTEGER NOT NULL DEFAULT 0,
    embedding_model_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'idle',
    progress_json TEXT NOT NULL DEFAULT '{}',
    last_indexed_at REAL,
    error TEXT
);

-- Providers -------------------------------------------------------------------------
-- kind: simulated | openai_compatible | ollama | worker_pool | pinecone(n/a)
-- locality: local | private_remote | cloud | worker_pool
CREATE TABLE providers (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    display_name TEXT NOT NULL,
    locality TEXT NOT NULL,
    base_url TEXT NOT NULL DEFAULT '',
    approved_classifications_json TEXT NOT NULL DEFAULT '["public"]',
    config_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 100,
    managed_by TEXT NOT NULL DEFAULT 'ui',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE provider_usage (
    provider_id TEXT NOT NULL,
    day TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_latency_ms INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (provider_id, day)
);

-- Distributed workers -----------------------------------------------------------------
CREATE TABLE worker_enrollments (
    id TEXT PRIMARY KEY,
    pool_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    label TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL UNIQUE,
    created_by TEXT,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    max_uses INTEGER NOT NULL DEFAULT 1,
    uses INTEGER NOT NULL DEFAULT 0,
    revoked_at REAL
);

-- status: active | revoked | expired | stale | exited
CREATE TABLE workers (
    id TEXT PRIMARY KEY,
    pool_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    enrollment_id TEXT REFERENCES worker_enrollments(id) ON DELETE SET NULL,
    name TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'active',
    capabilities_json TEXT NOT NULL DEFAULT '{}',
    models_json TEXT NOT NULL DEFAULT '[]',
    registered_at REAL NOT NULL,
    last_heartbeat_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    client_ip TEXT,
    jobs_completed INTEGER NOT NULL DEFAULT 0,
    jobs_failed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_workers_pool ON workers(pool_id, status);

-- status: queued | leased | completed | failed | cancelled | expired
CREATE TABLE inference_jobs (
    id TEXT PRIMARY KEY,
    pool_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    message_id TEXT,
    model TEXT NOT NULL DEFAULT '',
    classification TEXT NOT NULL,
    request_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 2,
    worker_id TEXT,
    lease_id TEXT,
    lease_expires_at REAL,
    last_seq INTEGER NOT NULL DEFAULT -1,
    output_text TEXT NOT NULL DEFAULT '',
    usage_json TEXT NOT NULL DEFAULT '{}',
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    deadline_at REAL NOT NULL
);
CREATE INDEX idx_jobs_pool_status ON inference_jobs(pool_id, status, created_at);

-- Coding workspace ----------------------------------------------------------------------
-- status: proposed | applied | rejected | failed | stale
CREATE TABLE patches (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'proposed',
    files_json TEXT NOT NULL,
    diff_text TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'user',
    created_by TEXT,
    created_at REAL NOT NULL,
    decided_at REAL,
    decided_by TEXT,
    applied_at REAL,
    backup_ref TEXT,
    error TEXT
);
CREATE INDEX idx_patches_project ON patches(project_id, created_at);

-- status: pending_approval | queued | running | completed | failed | timeout | cancelled | interrupted | rejected
CREATE TABLE executions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    command_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_approval',
    origin TEXT NOT NULL DEFAULT 'user',
    requested_by TEXT,
    approved_by TEXT,
    limits_json TEXT NOT NULL DEFAULT '{}',
    exit_code INTEGER,
    output TEXT NOT NULL DEFAULT '',
    output_truncated INTEGER NOT NULL DEFAULT 0,
    container_id TEXT,
    error TEXT,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL
);
CREATE INDEX idx_executions_project ON executions(project_id, created_at);

-- Orchestration -------------------------------------------------------------------------------
CREATE TABLE workflows (
    id TEXT PRIMARY KEY,
    owner_id TEXT REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    definition_json TEXT NOT NULL,
    builtin INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

-- status: pending | running | paused | budget_exhausted | completed | failed | cancelled
CREATE TABLE workflow_runs (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    classification TEXT NOT NULL DEFAULT 'private',
    input_json TEXT NOT NULL,
    budget_json TEXT NOT NULL DEFAULT '{}',
    usage_json TEXT NOT NULL DEFAULT '{}',
    stage TEXT NOT NULL DEFAULT '',
    final_report TEXT,
    error TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL
);

-- status: pending | running | completed | failed | skipped | cancelled
CREATE TABLE workflow_steps (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    reviewer_key TEXT NOT NULL,
    provider_id TEXT,
    model TEXT,
    optional INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    prompt_hash TEXT,
    output_text TEXT,
    findings_json TEXT,
    error TEXT,
    started_at REAL,
    finished_at REAL,
    UNIQUE(run_id, stage, reviewer_key)
);
CREATE INDEX idx_steps_run ON workflow_steps(run_id, seq);

-- Agent handoff / persistent task records -------------------------------------------------------
CREATE TABLE task_records (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    run_id TEXT REFERENCES workflow_runs(id) ON DELETE SET NULL,
    objective TEXT NOT NULL,
    revision TEXT NOT NULL DEFAULT '',
    planned_changes TEXT NOT NULL DEFAULT '',
    files_json TEXT NOT NULL DEFAULT '[]',
    work_completed TEXT NOT NULL DEFAULT '',
    tests_executed TEXT NOT NULL DEFAULT '',
    remaining_issues TEXT NOT NULL DEFAULT '',
    next_action TEXT NOT NULL DEFAULT '',
    last_agent TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

-- Audit and settings ------------------------------------------------------------------------------
CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX idx_audit_ts ON audit_log(ts);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at REAL NOT NULL
);
