-- Requests to providers that failed: only what kind of failure, never what the provider wrote, was asked or was answered.
CREATE TABLE provider_failures (
    id INTEGER PRIMARY KEY,
    -- no reference: the record outlives the entry
    provider_id TEXT NOT NULL,
    model TEXT NOT NULL,
    -- chat | embeddings
    subject TEXT NOT NULL,
    code TEXT NOT NULL,
    -- 1: the provider may have worked on it before it failed
    maybe_processed INTEGER NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX idx_provider_failures_at ON provider_failures(at);
