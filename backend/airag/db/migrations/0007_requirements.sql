-- RC6: requirements, the tests that belong to them, and evidence that is tied to one exact content.

-- One sentence, list entry or form field of the task. ``quote`` and ``pos`` point into the task as it was given, which stays the
-- authority; ``text`` is what a person may correct. Rows are never dropped: what is not a requirement has the type 'context'.
-- type: functional | compatibility | performance | testing | docs | restriction | excluded | context
-- priority: must | optional. decision: '' | confirmed | waived | not_applicable (only a person writes it)
CREATE TABLE agent_requirements (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    key TEXT NOT NULL,                          -- R1, R2 ...: stable for the whole run
    rev INTEGER NOT NULL DEFAULT 1,             -- raised by every change of the text; older evidence then counts no more
    text TEXT NOT NULL,
    quote TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,                       -- request | spec | criteria | restriction | user | model
    pos INTEGER NOT NULL DEFAULT -1,            -- where ``quote`` begins in the request or the specification
    section TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'must',
    question TEXT NOT NULL DEFAULT '',          -- what is unclear about it
    answer TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL DEFAULT '',
    decision_note TEXT NOT NULL DEFAULT '',
    decision_content TEXT NOT NULL DEFAULT '',  -- fingerprint of the files that a person looked at when confirming
    decided_by TEXT,
    decided_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (run_id, key)
);

-- Tests that say which requirement they check. origin: acceptance (written from the task before the change, in a request of its
-- own) | example (taken literally from the task by the application) | owner (named by a person) | change (written with the change)
CREATE TABLE agent_tests (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    requirement TEXT NOT NULL,                  -- key
    requirement_rev INTEGER NOT NULL,
    path TEXT NOT NULL,
    name TEXT NOT NULL,                         -- of the test function, Class::name for methods
    origin TEXT NOT NULL,
    body_sha256 TEXT NOT NULL DEFAULT '',       -- of the approved test function; another body is another test
    before TEXT NOT NULL DEFAULT '',            -- without the change: failed | passed | not_loaded | '' (not known)
    info_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'active',      -- active | replaced
    provider_id TEXT,
    model TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX idx_agent_tests_run ON agent_tests(run_id, requirement);

-- What was observed. A row says something about the present state only while ``content`` is the fingerprint of the working copy.
-- kind: test | existing (all tests that passed before) | check (looked up by the application) | inspection (a model's opinion)
CREATE TABLE agent_evidence (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
    requirement TEXT NOT NULL,
    requirement_rev INTEGER NOT NULL,
    kind TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',           -- the test, or what was looked at
    origin TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL,                      -- passed | failed | skipped | missing | supports | contradicts
    detail TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    execution_id TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX idx_agent_evidence_run ON agent_evidence(run_id, content, requirement);

-- Keys of the requirements a step is for.
ALTER TABLE agent_items ADD COLUMN covers_json TEXT NOT NULL DEFAULT '[]';
-- How thoroughly the run works, why, and every change of it.
ALTER TABLE agent_runs ADD COLUMN strategy_json TEXT NOT NULL DEFAULT '{}';
-- In how many requests an entry was given to a model, and when last.
ALTER TABLE project_memory ADD COLUMN used INTEGER NOT NULL DEFAULT 0;
ALTER TABLE project_memory ADD COLUMN used_at REAL;
