-- 0001_foundation: task persistence (docs/10 §3 "Tasks").
-- schema_migrations is created by the migration runner itself.
-- tasks.conversation_id is added by the Phase 4 migration that creates `conversations`.

CREATE TABLE tasks (
  id               TEXT PRIMARY KEY,
  parent_id        TEXT REFERENCES tasks(id) ON DELETE CASCADE,
  kind             TEXT NOT NULL,
  title            TEXT NOT NULL,
  status           TEXT NOT NULL CHECK (status IN ('pending','queued','running','waiting_approval',
                     'paused','cancelling','cancelled','succeeded','failed','timed_out','interrupted')),
  resource_class   TEXT NOT NULL DEFAULT 'io'
                     CHECK (resource_class IN ('io','cpu_heavy','llm','browser','elevated')),
  priority         INTEGER NOT NULL DEFAULT 50 CHECK (priority BETWEEN 0 AND 100),
  progress         REAL,
  progress_message TEXT,
  requested_by     TEXT NOT NULL,
  input_json       TEXT NOT NULL DEFAULT '{}',
  result_json      TEXT,
  error_json       TEXT,
  resumable        INTEGER NOT NULL DEFAULT 0 CHECK (resumable IN (0,1)),
  pausable         INTEGER NOT NULL DEFAULT 0 CHECK (pausable IN (0,1)),
  checkpoint_json  TEXT,
  timeout_s        REAL,
  attempt          INTEGER NOT NULL DEFAULT 1,
  created_at       TEXT NOT NULL,
  started_at       TEXT,
  finished_at      TEXT
);

CREATE INDEX ix_tasks_status ON tasks(status, priority DESC, created_at);
CREATE INDEX ix_tasks_parent ON tasks(parent_id);

CREATE TABLE task_events (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id   TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  ts        TEXT NOT NULL,
  type      TEXT NOT NULL,
  data_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX ix_task_events_task ON task_events(task_id, id);
