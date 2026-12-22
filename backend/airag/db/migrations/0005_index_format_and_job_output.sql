-- Which chunk layout a document's stored chunks have, so that an upgrade rebuilds them one by one and an interrupted
-- rebuild resumes (0.1.0rc4). Empty: built by an older version.
ALTER TABLE documents ADD COLUMN chunk_format TEXT NOT NULL DEFAULT '';
-- The text a worker generates belongs to the message, where a strict answer is checked before it is stored. The job only
-- counts characters.
ALTER TABLE inference_jobs ADD COLUMN output_chars INTEGER NOT NULL DEFAULT 0;
UPDATE inference_jobs SET output_chars = length(output_text), output_text = '';
