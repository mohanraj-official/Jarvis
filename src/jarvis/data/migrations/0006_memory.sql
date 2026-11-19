-- 0006_memory: personal memory, projects and indexed documents (docs/10 §3, Phase 8).

CREATE TABLE projects (
  id             TEXT PRIMARY KEY,
  name           TEXT NOT NULL UNIQUE,
  root_path      TEXT,
  description    TEXT,
  created_at     TEXT NOT NULL,
  last_opened_at TEXT,
  settings_json  TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE memories (
  id           TEXT PRIMARY KEY,
  kind         TEXT NOT NULL CHECK (kind IN ('preference','instruction','fact','note','project')),
  title        TEXT NOT NULL,
  content      TEXT NOT NULL,
  source       TEXT NOT NULL CHECK (source IN ('user','assistant_accepted','imported')),
  pinned       INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0,1)),
  project_id   TEXT REFERENCES projects(id) ON DELETE CASCADE,
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  last_used_at TEXT
);
CREATE INDEX ix_memories_kind ON memories(kind, updated_at DESC);

CREATE VIRTUAL TABLE memories_fts USING fts5(
  title, content, content='memories', content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, title, content) VALUES (new.rowid, new.title, new.content);
END;
CREATE TRIGGER memories_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, title, content)
    VALUES ('delete', old.rowid, old.title, old.content);
END;
CREATE TRIGGER memories_au AFTER UPDATE OF title, content ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, title, content)
    VALUES ('delete', old.rowid, old.title, old.content);
  INSERT INTO memories_fts(rowid, title, content) VALUES (new.rowid, new.title, new.content);
END;

CREATE TABLE memory_suggestions (
  id                TEXT PRIMARY KEY,
  kind              TEXT NOT NULL CHECK (kind IN ('preference','instruction','fact','note','project')),
  title             TEXT NOT NULL,
  content           TEXT NOT NULL,
  origin_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
  conversation_id   TEXT REFERENCES conversations(id) ON DELETE SET NULL,
  status            TEXT NOT NULL CHECK (status IN ('pending','accepted','rejected')),
  memory_id         TEXT REFERENCES memories(id) ON DELETE SET NULL,
  created_at        TEXT NOT NULL
);
CREATE INDEX ix_suggestions_status ON memory_suggestions(status, created_at DESC);

-- Folders the user chose to index (resume point = last finished path, in sorted order).
CREATE TABLE indexed_folders (
  id            TEXT PRIMARY KEY,
  path          TEXT NOT NULL UNIQUE,
  project_id    TEXT REFERENCES projects(id) ON DELETE SET NULL,
  status        TEXT NOT NULL DEFAULT 'idle'
                  CHECK (status IN ('idle','indexing','paused','done','failed')),
  checkpoint    TEXT,
  files_total   INTEGER NOT NULL DEFAULT 0,
  files_done    INTEGER NOT NULL DEFAULT 0,
  files_indexed INTEGER NOT NULL DEFAULT 0,
  files_skipped INTEGER NOT NULL DEFAULT 0,
  files_failed  INTEGER NOT NULL DEFAULT 0,
  error         TEXT,
  created_at    TEXT NOT NULL,
  last_run_at   TEXT
);

CREATE TABLE documents (
  id         TEXT PRIMARY KEY,
  path       TEXT NOT NULL UNIQUE,
  folder_id  TEXT REFERENCES indexed_folders(id) ON DELETE CASCADE,
  project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
  sha256     TEXT NOT NULL,
  size       INTEGER NOT NULL,
  mtime      TEXT NOT NULL,
  mime       TEXT,
  status     TEXT NOT NULL CHECK (status IN ('indexed','failed','skipped')),
  error      TEXT,
  indexed_at TEXT
);
CREATE INDEX ix_documents_folder ON documents(folder_id);

CREATE TABLE document_chunks (
  id          TEXT PRIMARY KEY,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ordinal     INTEGER NOT NULL,
  content     TEXT NOT NULL,
  start_char  INTEGER,
  end_char    INTEGER
);
CREATE INDEX ix_chunks_doc ON document_chunks(document_id, ordinal);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
  content, content='document_chunks', content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER chunks_ai AFTER INSERT ON document_chunks BEGIN
  INSERT INTO chunks_fts(rowid, content) VALUES (new.rowid, new.content);
END;
CREATE TRIGGER chunks_ad AFTER DELETE ON document_chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, content) VALUES ('delete', old.rowid, old.content);
END;

-- docs/10 §4: columns that reference projects are added by the migration that creates it.
ALTER TABLE conversations ADD COLUMN project_id TEXT REFERENCES projects(id) ON DELETE SET NULL;
ALTER TABLE workspaces ADD COLUMN project_id TEXT REFERENCES projects(id) ON DELETE SET NULL;
