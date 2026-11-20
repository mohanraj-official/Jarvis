-- 0007_tasks_ext: task notifications and history retention (docs/14, Phase 15).
-- notify: TaskSpec.notify kept on the record, so notifications (and their suppression) also
-- apply to tasks finished after a restart or resumed later.
ALTER TABLE tasks ADD COLUMN notify TEXT NOT NULL DEFAULT 'on_failure'
  CHECK (notify IN ('never','on_failure','always'));
-- retention purges finished tasks by age
CREATE INDEX IF NOT EXISTS idx_tasks_finished ON tasks(finished_at);
CREATE INDEX IF NOT EXISTS idx_tasks_kind ON tasks(kind, created_at);
