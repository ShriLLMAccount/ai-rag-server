-- How an answer relates to its sources: mode, outcome, checked statements, withheld statements, conflicts (0.1.0rc4).
-- NULL for user messages and for answers written before this version.
ALTER TABLE messages ADD COLUMN grounding_json TEXT;
