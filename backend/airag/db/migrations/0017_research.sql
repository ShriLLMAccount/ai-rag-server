-- Web research: search services that an administrator has set up, questions that a person has approved, and excerpts that a person has chosen.
-- Nothing of it is part of the index or of the memory of a project.
CREATE TABLE research_services (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    display_name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE research_queries (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    service_id TEXT NOT NULL,
    service_name TEXT NOT NULL,
    host TEXT NOT NULL,
    -- exactly what was sent
    query TEXT NOT NULL,
    -- sent (no answer yet) | done | failed (certainly not carried out) | unknown (it may have been carried out)
    status TEXT NOT NULL,
    error TEXT NOT NULL DEFAULT '',
    results_json TEXT NOT NULL DEFAULT '[]',
    asked_at REAL NOT NULL,
    finished_at REAL
);
CREATE INDEX idx_research_queries_conversation ON research_queries(conversation_id, asked_at);

CREATE TABLE research_excerpts (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    query_id TEXT REFERENCES research_queries(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    text TEXT NOT NULL,
    -- the date that the service gives, in its own words
    published TEXT NOT NULL DEFAULT '',
    -- the name of the service, or '' if a person has entered it
    service TEXT NOT NULL DEFAULT '',
    retrieved_at REAL NOT NULL
);
CREATE INDEX idx_research_excerpts_conversation ON research_excerpts(conversation_id, retrieved_at);

-- How often a service was asked. It outlives the conversations, whose texts are deleted with them.
CREATE TABLE research_usage (
    service_id TEXT NOT NULL,
    day TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (service_id, day)
);
