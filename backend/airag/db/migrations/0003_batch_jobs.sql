-- RC3: manually carried batch jobs (export a job file, run it in a notebook you start yourself, import the result).
-- status: exported | imported | expired | cancelled. A job can be imported exactly once (atomic status transition).
CREATE TABLE batch_jobs (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    message_id TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    model TEXT NOT NULL,
    classification TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'exported',
    input_digest TEXT NOT NULL,
    job_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    imported_at REAL,
    result_digest TEXT,
    result_chars INTEGER
);
CREATE INDEX idx_batch_jobs_owner ON batch_jobs(owner_id, created_at);
CREATE INDEX idx_batch_jobs_message ON batch_jobs(message_id);
