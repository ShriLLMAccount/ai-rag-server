-- RC9: what every request to a provider that may charge has cost, as far as that is known. One row is written BEFORE the request
-- leaves, so that requests that run at the same time know of each other, and one that is cut off is not forgotten.
-- state: in_flight | settled
-- cost_kind: reserved        in flight: ``reserved_usd`` is held against the budget
--          | confirmed_zero  the provider said that this request cost nothing
--          | advertised_zero its price list says zero, and it did not say what the request cost
--          | estimated       tokens that were counted, times a price from a list or from the owner
--          | reported        the provider said what it cost
--          | refused         the provider refused the request (an HTTP error); no cost is expected
--          | unknown         nothing says what it cost: cancelled, cut off, no usage numbers, no price
-- Unknown is never shown or added up as zero.
CREATE TABLE provider_requests (
    id INTEGER PRIMARY KEY,
    provider_id TEXT NOT NULL,                  -- no reference: the record outlives the entry
    account TEXT NOT NULL,                      -- fingerprint of host and name of the key variable: two entries can share an account
    model TEXT NOT NULL,
    purpose TEXT NOT NULL,                      -- chat | embeddings | review | agent | test | evaluation | research | trial
    free_only INTEGER NOT NULL,
    state TEXT NOT NULL,
    cost_kind TEXT NOT NULL,
    cost_usd REAL,                              -- NULL: not known
    reserved_usd REAL,                          -- the most that was expected; NULL: no price is known
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    detail TEXT NOT NULL DEFAULT '',            -- why it is unknown; never what was asked or answered
    remote_id TEXT NOT NULL DEFAULT '',         -- the provider's name for this answer, to ask for its cost later
    holder TEXT NOT NULL,                       -- server | cli: whose restart ends it
    started_at REAL NOT NULL,
    expires_at REAL NOT NULL,                   -- in flight after this moment: nobody waits for it any more
    ended_at REAL,
    acknowledged_at REAL                        -- the owner has looked at the account
);
CREATE INDEX idx_provider_requests_open ON provider_requests(account, state, cost_kind);
CREATE INDEX idx_provider_requests_time ON provider_requests(started_at);
-- The last list of models of a provider, so that a choice is possible after a restart without asking the provider again.
-- It never vouches for a price: ``free_only`` fetches its own.
CREATE TABLE provider_lists (
    provider_id TEXT PRIMARY KEY REFERENCES providers(id) ON DELETE CASCADE,
    setup TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    models_json TEXT NOT NULL
);
