-- RC8: what was really tried with a provider, and how it ended. A row counts only while ``setup`` is the fingerprint of the
-- provider's present address, credential reference and settings of the model: after a change nothing is known again.
-- subject: connection | authentication | discovery | chat | streaming | usage_reporting | embeddings | structured_output | tools
--          | vision | cancellation
-- outcome: ok | failed | unclear (it answered, but the answer does not show whether it can)
-- origin:  test (a diagnosis that a person started) | use (a request of the application)
CREATE TABLE provider_checks (
    provider_id TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model TEXT NOT NULL,                        -- '' for the subjects that concern no model
    subject TEXT NOT NULL,
    outcome TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',            -- never contains what a model wrote or what it was asked
    origin TEXT NOT NULL,
    setup TEXT NOT NULL,
    checked_at REAL NOT NULL,
    PRIMARY KEY (provider_id, model, subject)
);
