-- Who works on an evaluation: the server, or a command beside it. The one who works says so every few seconds; a start of the server ends only what
-- the server itself had begun, and the page can ask another process to stop.
ALTER TABLE evaluations ADD COLUMN holder TEXT NOT NULL DEFAULT '';
ALTER TABLE evaluations ADD COLUMN alive_until REAL;
ALTER TABLE evaluations ADD COLUMN stop_requested INTEGER NOT NULL DEFAULT 0;
-- When somebody first read the single answers of a held-out set. From then on the set is not unseen any more.
ALTER TABLE evaluations ADD COLUMN answers_read_at REAL;
-- The budget of an account is counted before every request.
CREATE INDEX idx_provider_requests_account ON provider_requests(account, started_at);
