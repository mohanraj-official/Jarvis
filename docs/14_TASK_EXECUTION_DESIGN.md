# 14 — Task Execution Design

Concurrency ownership is defined in [08 §4](08_SYSTEM_ARCHITECTURE.md) (ADR-002). This document defines tasks: states, scheduling, cancellation, timeouts, progress, persistence and resumption.

## 1. What is a task

Any operation that may take > 500 ms or involves an external process, model inference, network, or user approval runs as a **task** managed by `TaskManager`. Short L1 tool calls inside a chat turn run as child tasks of the turn's task so they appear in traces but not as separate notifications.

```python
class TaskSpec(BaseModel):
    kind: str                     # "chat.turn", "model.download", "media.transcribe", "agent.run", ...
    title: str
    resource_class: Literal["io","cpu_heavy","llm","browser","elevated"]
    priority: int = 50            # 0..100, higher first; user-interactive = 80
    timeout_s: float | None = None
    resumable: bool = False
    pausable: bool = False
    parent_id: str | None = None
    requested_by: str = "user"
    notify: Literal["never","on_failure","always"] = "on_failure"
    input: dict = {}

TaskFn = Callable[[TaskContext], Awaitable[dict | None]]

class TaskContext:
    task_id: str
    cancel: CancelToken
    def progress(self, fraction: float | None, message: str | None = None) -> None   # throttled to 4 Hz
    def event(self, type: str, data: dict) -> None
    async def checkpoint(self, state: dict) -> None                                    # resumable tasks
    async def wait_if_paused(self) -> None
    def spawn_child(self, spec: TaskSpec, fn: TaskFn) -> TaskHandle
```

## 2. States

```
PENDING ──► QUEUED ──► RUNNING ──► SUCCEEDED
                │         │  │ ├──► FAILED
                │         │  │ ├──► TIMED_OUT
                │         │  │ └──► CANCELLING ──► CANCELLED
                │         │  ├──► WAITING_APPROVAL ──► RUNNING | CANCELLED (rejected)
                │         │  └──► PAUSED ──► RUNNING | CANCELLING
                └─────────┴──► CANCELLED (cancelled before start)
(app exit/crash while RUNNING/WAITING_APPROVAL/PAUSED) ──► INTERRUPTED (set at next startup)
INTERRUPTED + resumable ──► (user Resume) ──► QUEUED with checkpoint
```
Terminal: `SUCCEEDED, FAILED, TIMED_OUT, CANCELLED, INTERRUPTED`. INTERRUPTED (resume) and FAILED with a retryable error or TIMED_OUT (retry) may go back to QUEUED: a new run of the same task id with `attempt += 1` (Phase 15).
Every transition is validated by a transition table (unit-tested) and written to `tasks` + `task_events` + `task.updated` event.

## 3. Scheduling

- One `asyncio.PriorityQueue` per manager; dispatcher coroutine assigns slots.
- **Resource-class slots** (defaults): `llm`=1, `cpu_heavy`=1, `browser`=1, `elevated`=1, `io`=4.
- **Exclusive heavy rule:** `llm` and `cpu_heavy` tasks may run together only if `ModelManager` reports the combined estimated RAM fits the budget; otherwise the lower-priority one waits (FR-TSK-002).
- Interactive chat turns get priority 80 and may **preempt** queued background tasks (not running ones).
- Resource policy (Phase 15): before starting `llm`/`cpu_heavy` tasks check battery and available RAM; if below thresholds, task stays `QUEUED` with message "Waiting: battery below 20 %" (user can override per task).

### 3.1 Implemented (Phase 15, ADR-038)
- **Where the gate sits:** the policy gate runs in `TaskManager._admit` before the slot is taken. It is synchronous, because an await there broke first-in-first-out within a priority. It is skipped for io/browser/elevated classes and for interactive work (priority ≥ 80): chat answers are never held back, since ModelManager already refuses models that do not fit.
- **While a task waits:** it stays QUEUED with the reason as `progress_message` plus a `waiting` event. It is woken when any task finishes, on settings changes and on Start anyway, and re-checked at most every 30 s for battery and memory.
- **Settings:** `tasks.policy_enabled`, `battery_min_percent` (20), `ram_min_gb` (1.5), `heavy_pair_min_gb` (3.0; llm + cpu_heavy side by side).
- **Preemption:** priority slots (FIFO within a priority) let interactive work overtake queued, never running, tasks.
- **Resume / retry:** kinds register a resumer `(record, checkpoint) → task function` (`memory.index`, `model.download`, `tool.media.transcribe|subtitles|summarize`).
  - At start-up, tasks that were still waiting are queued again; running ones stay INTERRUPTED until the user resumes them.
  - A damaged checkpoint leaves the task FAILED with a hint.
  - Elevated tasks are never resumed or retried.
  - Resumed tool tasks run through the executor again as UNTRUSTED (permissions re-checked, changes asked).
- **Notifications:** `tasks.notifications.decide()` applies `TaskSnapshot.notify` (now stored, migration 0007): failures for on_failure/always, successes for always, steps never. Do Not Disturb suppresses Windows notifications only; a click opens the task.
- **Retention:** `tasks.retention_days` (90). A daily `tasks.retention` task (priority 5) deletes finished top-level tasks with their steps and events.

## 4. Cancellation

1. `TaskManager.cancel(id)` → state `CANCELLING` → `asyncio.Task.cancel()` on the task's coroutine and `cancel_token.set()`.
2. Tools/integrations must: check `cancel` at loop boundaries; wrap awaits so `CancelledError` propagates; on cancellation **kill child process trees** via `ProcessSupervisor.kill_tree` (Job Object) and remove partial outputs (or keep with `.partial` suffix when useful, e.g. downloads for resume).
3. Thread-bound work (`to_thread`) cannot be interrupted: such work must be chunked (≤ 250 ms per chunk) or moved to a worker process.
4. Deadline: if not terminal within 3 s → force kill processes; task becomes `CANCELLED` with event `forced=true` (NFR-PERF-008).
5. Parent cancellation cascades to children; child failure fails parent unless parent handles it.

## 5. Timeouts

- `TaskSpec.timeout_s` enforced with `asyncio.timeout`; tools have their own `ToolSpec.timeout_s`.
- Defaults: chat turn 300 s · tool 30 s · model download none (progress-stall timeout 120 s) · transcription 2 h · agent run 600 s · approval wait 300 s (counts separately; task clock paused while `WAITING_APPROVAL`).
- Timeout → `TIMED_OUT` with `ErrorInfo(code=E_TIMEOUT, hint=…)`.

## 6. Progress reporting

- `progress(fraction, message)` — fraction `None` = indeterminate. Throttled (≤ 4 events/s per task) to protect the UI.
- Sources: Ollama pull progress (bytes), FFmpeg `-progress` (`out_time_ms / duration`), STT segments, batch file ops (items done / total), agent steps (step / max_steps, indeterminate inside steps).
- UI shows elapsed time and, when fraction is known, ETA after 10 % progress.

## 7. Pause / resume

- Pause is cooperative: tasks call `await ctx.wait_if_paused()` at safe points. Only tasks declaring `pausable=True` show the Pause button (batch file ops, indexing, downloads, transcription between segments).
- Resume after restart requires `resumable=True` and a checkpoint (e.g. indexing: last processed file; download: Ollama resumes partial pulls natively; transcription: last completed segment end-time).

## 8. Child processes

| Process | Lifetime | Supervisor rules |
|---|---|---|
| `ollama serve` | Long-lived service (only if JARVIS started it) | Health check every 30 s; restart with back-off; stop on exit |
| STT worker | Long-lived while voice/transcription enabled | JSON-lines protocol over stdin/stdout; restart ≤ 3 per 5 min |
| Piper | Per utterance or long-lived streaming | Killed on barge-in |
| FFmpeg, git, command templates | Per task | Killed on cancel/timeout |
| Edge (Playwright) | While browser session open | Closed on idle (10 min) and on exit |
| Elevated helper | One operation | Not killable by JARVIS (elevated); has its own 10 min timeout |

All processes are created with `CREATE_NO_WINDOW`, `BELOW_NORMAL_PRIORITY_CLASS` (except UI-adjacent ones), and attached to a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` so they die if JARVIS crashes (NFR-REL-005).

## 9. Error handling

- Task functions return a result dict or raise. `ToolError`/`TaskError` carry `ErrorInfo`; other exceptions → `E_INTERNAL` with `trace_id`.
- Retries: only for `retryable=True` errors, max 2, exponential back-off (1 s, 4 s), never for actions with side effects unless the tool is idempotent.
- Notifications per `TaskSpec.notify`; failures always produce an entry in the Tasks page with hint.

## 10. Testing hooks
- `FakeClock`, `FakeProcessSupervisor`, and a deterministic `TaskManager(dispatch="manual")` mode for unit tests.
- Required tests: transition table; cancel before start; cancel while running (coroutine, subprocess, to_thread chunked); timeout; parent/child cascade; interrupted-on-startup; resource slot exclusivity; progress throttling; pause/resume.
