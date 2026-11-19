# Phase 15 — Background Task Manager and Notifications

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Complete the task system started in Phase 1: persistent priority queue, resource-aware scheduling (RAM/battery policy), pause/resume, checkpoint-based resume after restart, retry, full Tasks page, Windows notifications with actions, task history retention, and a resource monitor integrated with the System Monitor page.

## 2. Documentation to read
`docs/14` (all), `09` M15, `10` (tasks), `13` §4.5, `04` REL-002, `02` SC-16, SC-17, checklist TSK.

## 3. Preconditions
- [ ] Phases 1–14 *Completed*; tests pass; inventory all existing task kinds and their pausable/resumable declarations.

## 4. Dependencies
None required. Windows toast with action buttons: use Qt tray notifications; add a toast library only if actions are essential and license is free (ask first).

## 5. Files
```
src/jarvis/tasks/{scheduler,policy,resume,retention,notifications}.py (+ manager.py extensions)
src/jarvis/data/migrations/0006_tasks_ext.sql   (only if schema changes, e.g. attempt column)
src/jarvis/ui/pages/tasks.py (complete), ui/components/task_detail_drawer.py
tests/unit/tasks/*, tests/integration/test_task_resume.py, tests/integration/test_resource_policy.py
```

## 6. Depends on
All task-producing modules (download, chat turn, file batch, indexing, transcription, media, agent runs).

## 7. Interfaces
`docs/14` §1–7 (TaskSpec incl. `pausable`, `resumable`); events `task.*`.

## 8. Implementation requirements
1. Queue persistence: `QUEUED` tasks survive restart and are re-queued (if their kind registers a re-creatable function) or marked `interrupted` with reason.
2. Scheduler slots and exclusivity per `docs/14` §3; preemption of queued (not running) tasks by interactive work.
3. Resource policy: battery (< 20 % unplugged) and available RAM (< 1.5 GB) gate `llm`/`cpu_heavy` starts; per-task override; status message shown.
4. Pause/resume for pausable kinds; resume-after-restart for resumable kinds via checkpoints (indexing, transcription, batch file ops, downloads).
5. Retry action for failed retryable tasks (new attempt, same task id, `attempt` incremented).
6. Notifications: on completion/failure per `TaskSpec.notify`; clicking opens the task detail; Do-Not-Disturb setting; Windows Focus Assist respected by OS.
7. Retention: purge finished tasks older than 90 days (configurable) in a daily low-priority task.
8. Tasks page: Running/Queued/History tabs, filters, detail drawer (events timeline, tool calls, outputs, errors with hints), bulk cancel.
9. Header task indicator and tray badge reflect real counts.

## 9. UI/UX
`docs/13` §4.5; ETA after 10 %; empty states; keyboard navigation.

## 10. Security
Elevated tasks cannot be resumed automatically (always require fresh approval); resumed tasks re-check permissions (grants may have been revoked).

## 11. Error handling
Checkpoint corrupt → task `failed` with hint; re-queue of unknown kind → `interrupted`; notification failure ignored with log.

## 12. Async
Dispatcher is a single coroutine; no busy loops (event-driven wakeups); UI throttled updates.

## 13. Unit tests
scheduler fairness & exclusivity; policy gates; pause/resume protocol; retention selection; notification decision.

## 14. Integration tests
SC-16 cancel latency; SC-17 crash simulation (kill process during indexing → restart → interrupted → resume completes); resource policy with mocked battery/RAM.

## 15. Acceptance criteria
FR-TSK-001…007 with evidence; NFR-REL-002, NFR-PERF-008 verified.

## 16. Documentation
`docs/14` refinements, status files, checklist, `NEXT_STEP.md` → Phase 16.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
