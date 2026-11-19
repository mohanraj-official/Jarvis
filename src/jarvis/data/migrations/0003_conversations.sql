-- 0003_conversations: chat history (docs/10 §3 "Conversations", Phase 4).

CREATE TABLE conversations (
  id           TEXT PRIMARY KEY,
  title        TEXT NOT NULL DEFAULT 'New conversation',
  title_auto   INTEGER NOT NULL DEFAULT 1 CHECK (title_auto IN (0,1)),  -- 0 once the user renames it
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  archived     INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  profile      TEXT NOT NULL DEFAULT 'balanced',
  summary      TEXT,           -- rolling summary of turns that no longer fit the context window
  summary_upto TEXT            -- id of the last message covered by `summary`
);
CREATE INDEX ix_conversations_updated ON conversations(archived, updated_at DESC);

CREATE TABLE messages (
  id                TEXT PRIMARY KEY,
  conversation_id   TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role              TEXT NOT NULL CHECK (role IN ('system','user','assistant','tool')),
  content           TEXT NOT NULL,
  status            TEXT NOT NULL DEFAULT 'complete'
                      CHECK (status IN ('streaming','complete','cancelled','error')),
  superseded        INTEGER NOT NULL DEFAULT 0 CHECK (superseded IN (0,1)),  -- regenerated / edited away
  model             TEXT,
  prompt_tokens     INTEGER,
  completion_tokens INTEGER,
  tool_call_id      TEXT,
  trust             TEXT NOT NULL DEFAULT 'trusted' CHECK (trust IN ('trusted','untrusted')),
  metadata_json     TEXT NOT NULL DEFAULT '{}',
  created_at        TEXT NOT NULL
);
CREATE INDEX ix_messages_conv ON messages(conversation_id, created_at);

CREATE VIRTUAL TABLE messages_fts USING fts5(
  content, content='messages', content_rowid='rowid', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER messages_ai AFTER INSERT ON messages BEGIN
  INSERT INTO messages_fts(rowid, content) VALUES (new.rowid, new.content);
END;
CREATE TRIGGER messages_ad AFTER DELETE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.rowid, old.content);
END;
CREATE TRIGGER messages_au AFTER UPDATE OF content ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, content) VALUES ('delete', old.rowid, old.content);
  INSERT INTO messages_fts(rowid, content) VALUES (new.rowid, new.content);
END;

-- docs/10 §4: tasks.conversation_id is added by the migration that creates its target.
ALTER TABLE tasks ADD COLUMN conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL;
