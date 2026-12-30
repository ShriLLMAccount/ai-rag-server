-- Findings of a review after duplicates were joined, and what the user decided about each. The findings of the single reviewers stay
-- with their steps, so that every joined one can be traced back.
CREATE TABLE review_findings (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    data_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',        -- open | confirmed | rejected | fixed: only ever set by the user
    note TEXT NOT NULL DEFAULT '',
    decided_at REAL,
    UNIQUE(run_id, ordinal)
);
-- verdicts, whether the answer was cut off, tokens, which model answered
ALTER TABLE workflow_steps ADD COLUMN info_json TEXT;
-- the earlier review that this one repeats, to compare with it
ALTER TABLE workflow_runs ADD COLUMN again_of TEXT;
-- deleted by its owner, but reviews that used it still refer to it
ALTER TABLE workflows ADD COLUMN hidden_at REAL;
-- What a request belonged to (a review, an agent run, a conversation), so that its cost can be told and limited there.
ALTER TABLE provider_requests ADD COLUMN ref TEXT NOT NULL DEFAULT '';
CREATE INDEX idx_provider_requests_ref ON provider_requests(ref) WHERE ref <> '';
