-- RC8: where the owner of a project has agreed that its text may go to be embedded: "<embedding key> <address>", '' for nowhere.
-- Only embedders outside this computer need it. 'earlier': the project was embedded by a version that did not ask, and stays
-- agreed for the embedder that already has its text.
ALTER TABLE index_state ADD COLUMN embedding_consent TEXT NOT NULL DEFAULT '';
UPDATE index_state SET embedding_consent = 'earlier' WHERE embedding_model_key LIKE 'emb:%';
