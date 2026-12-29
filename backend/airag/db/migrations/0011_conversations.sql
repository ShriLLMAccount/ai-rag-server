-- Conversations: pinned ones, one that goes on from another, and answers that were replaced instead of deleted.
ALTER TABLE conversations ADD COLUMN pinned_at REAL;
ALTER TABLE conversations ADD COLUMN forked_from TEXT;

-- Asking again, or changing an earlier question, sets the old messages aside. They are neither shown in the conversation nor given
-- to a model any more, but they can be read under the message that took their place, and a conversation can go on from them.
ALTER TABLE messages ADD COLUMN replaced_at REAL;
ALTER TABLE messages ADD COLUMN replaced_by TEXT;
CREATE INDEX idx_messages_replaced ON messages(replaced_by) WHERE replaced_by IS NOT NULL;

-- A summary of the beginning of a long conversation, written by a model because the user asked for it. It stands in for exactly
-- those messages (message_ids_json); once one of them is gone or changed, it is not used any more.
CREATE TABLE conversation_summaries (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    message_ids_json TEXT NOT NULL,
    text TEXT NOT NULL,
    provider_id TEXT,
    model TEXT,
    simulated INTEGER NOT NULL DEFAULT 0,
    edited INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
