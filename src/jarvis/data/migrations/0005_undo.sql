-- 0005_undo: undo journals for file batches (FR-SYS-006, Phase 6).
-- One journal per completed tool call that changed files in a reversible way (move, rename,
-- copy). `entries_json` lists the operations in the order they were done.

CREATE TABLE undo_journal (
  id           TEXT PRIMARY KEY,
  tool_call_id TEXT REFERENCES tool_calls(id) ON DELETE SET NULL,
  tool         TEXT NOT NULL,
  summary      TEXT NOT NULL,
  entries_json TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  undone_at    TEXT,
  status       TEXT NOT NULL DEFAULT 'done' CHECK (status IN ('done','undone','partial'))
);
CREATE INDEX ix_undo_created ON undo_journal(created_at DESC);
