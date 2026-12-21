-- RC3: embedding consistency.
--
-- documents.embedding_key records WHICH embedding configuration produced (or deliberately skipped) a document's
-- vectors, so a project can tell whether its vector index is complete for the current embedder, and an interrupted
-- re-embedding resumes where it stopped instead of mixing models. '' = no vectors; 'skip:<key>' = not embedded on
-- purpose (the embedder was not approved for the document's data classification).
ALTER TABLE documents ADD COLUMN embedding_key TEXT NOT NULL DEFAULT '';

-- index_state.embedding_profile_json: the profile (model, revision, dimensions, normalisation, prefixes) and the
-- chunking configuration the finished index was built with. Informational and used to detect a chunking change.
ALTER TABLE index_state ADD COLUMN embedding_profile_json TEXT NOT NULL DEFAULT '{}';

-- Backfill from existing vectors so an RC2 index is not discarded on upgrade.
UPDATE documents SET embedding_key = COALESCE((
    SELECT e.model_key FROM embeddings e JOIN chunks c ON c.id = e.chunk_id
    WHERE c.document_id = documents.id LIMIT 1), '');

CREATE INDEX idx_documents_embedding_key ON documents(project_id, embedding_key);
