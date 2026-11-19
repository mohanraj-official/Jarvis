-- 0004_security: tool calls, approvals, grants, audit log, authorised locations (docs/10 §3, Phase 5).

CREATE TABLE tool_calls (
  id              TEXT PRIMARY KEY,
  task_id         TEXT REFERENCES tasks(id) ON DELETE SET NULL,
  conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
  agent_id        TEXT NOT NULL,
  tool            TEXT NOT NULL,
  args_json       TEXT NOT NULL,                       -- redacted
  level           INTEGER NOT NULL CHECK (level IN (1,2,3)),
  risk            TEXT NOT NULL DEFAULT '',            -- comma-separated RiskFlag values
  origin          TEXT NOT NULL DEFAULT 'trusted' CHECK (origin IN ('trusted','untrusted')),
  decision        TEXT CHECK (decision IN ('auto_allowed','approved','denied_policy','rejected_user','timed_out_approval')),
  status          TEXT NOT NULL CHECK (status IN ('running','ok','error','denied','cancelled','timeout')),
  error_code      TEXT,
  result_summary  TEXT,                                -- redacted, short
  started_at      TEXT NOT NULL,
  finished_at     TEXT,
  duration_ms     INTEGER
);
CREATE INDEX ix_tool_calls_started ON tool_calls(started_at DESC);
CREATE INDEX ix_tool_calls_tool ON tool_calls(tool, started_at DESC);

CREATE TABLE approvals (
  id           TEXT PRIMARY KEY,
  tool_call_id TEXT NOT NULL REFERENCES tool_calls(id) ON DELETE CASCADE,
  preview_json TEXT NOT NULL,
  requested_at TEXT NOT NULL,
  decided_at   TEXT,
  decision     TEXT CHECK (decision IN ('allow_once','allow_session','allow_always','deny','timeout'))
);

-- Persistent ("Always allow") grants. Session grants live in memory only.
CREATE TABLE permission_grants (
  id           TEXT PRIMARY KEY,
  tool_pattern TEXT NOT NULL,
  scope_json   TEXT NOT NULL DEFAULT '{}',
  effect       TEXT NOT NULL CHECK (effect IN ('allow','deny')),
  created_at   TEXT NOT NULL,
  expires_at   TEXT,
  note         TEXT
);

CREATE TABLE audit_log (
  seq          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts           TEXT NOT NULL,
  actor        TEXT NOT NULL,
  action       TEXT NOT NULL,
  target       TEXT,
  level        INTEGER,
  outcome      TEXT NOT NULL,
  details_json TEXT NOT NULL DEFAULT '{}',
  prev_hash    TEXT NOT NULL,
  hash         TEXT NOT NULL      -- sha256(prev_hash || canonical JSON of the row without hash)
);
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

-- Authorised locations. `project_id` is added by the Phase 8 migration that creates `projects`.
CREATE TABLE workspaces (
  id         TEXT PRIMARY KEY,
  path       TEXT NOT NULL UNIQUE,          -- canonical, case-folded
  label      TEXT NOT NULL,
  access     TEXT NOT NULL CHECK (access IN ('read','read_write')),
  kind       TEXT NOT NULL DEFAULT 'folder' CHECK (kind IN ('folder','dev_project')),
  created_at TEXT NOT NULL
);
