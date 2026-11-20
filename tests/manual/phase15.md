# Manual / measured record: Phase 15 (background task manager and notifications)

Date: 2026-11-20 · Lenovo 83UR · Windows 11 Home 26300

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M15-01 | Dependencies | None. Notifications use the Qt tray (Windows notifications); no toast library with action buttons, because clicking the notification opens the task, which is enough (prompt 15 §4) |
| M15-02 | Inventory of task kinds | See the table below |

## Task kinds (prompt 15 §3)
| Kind | Class | Pausable | Resumable after a restart | How |
|---|---|---|---|---|
| `chat.turn`, `chat.title`/`chat.summary` | llm | no | no (ask again) | — |
| `agent.run` / `agent.step` | llm / io | no | no: a plan run is re-run from its plan card (Retry / Skip) | — |
| `memory.index` | io | yes | **yes** | the folder's own checkpoint (last file) |
| `model.download` | io | no | **yes** | Ollama continues partial downloads |
| `tool.media.transcribe` / `subtitles` / `summarize` | cpu_heavy | no | **yes** | the transcription checkpoint (last 30 s window); asked again as untrusted |
| other `tool.*` (file batches, images, media edits) | per tool | batches | no: the result names never overwrite, so a re-run is safe but must be asked for | — |
| `model.benchmark`, `system.check`, `dev.run` | llm / io | no | no (run again) | — |
| `voice.download`, `image.download` | io | no | no (press Download again; files are checksum-verified) | — |
| `tasks.retention` | io | no | runs daily anyway | — |
| `elevated.*` (inside `tool.elevated.*`) | elevated | no | **never automatically** | needs a fresh request and UAC |

## Verified automatically
- **Resource policy (unit, 10 cases):**
  - low battery unplugged, plugged in, above the threshold, no battery;
  - short memory; only heavy classes are gated; interactive work (priority ≥ 80) is never held back;
  - llm and cpu_heavy side by side only with 3 GB free;
  - the policy can be switched off and tuned.
- **Resource policy through the TaskManager (integration, mocked battery and memory):**
  - a background llm task waits with "Waiting: battery at 15 %…" while a chat answer runs, then starts within 0.2 s of plugging in;
  - short memory and Start anyway;
  - a cpu_heavy task waits for a running llm task, and is woken when that finishes (not polled);
  - interactive work overtakes queued background work, but never a running task;
  - first-in-first-out within a priority;
  - cancelling a waiting task.
- **SC-17 / NFR-REL-002:**
  - a real indexing process was killed at 40 of 240 files;
  - at the next start its task was INTERRUPTED and resumable;
  - Resume (attempt 2) finished in 0.6 s from the folder checkpoint, with all 240 documents indexed exactly once.
- **Re-queue:** a task still waiting when JARVIS closed is queued again (attempt 2) if its kind can be rebuilt; otherwise it stays interrupted with a reason.
- **Retry:**
  - a timed-out task is retried as attempt 2 and succeeds;
  - a non-temporary failure cannot be retried (the hint says why);
  - a damaged checkpoint marks the task failed with "start again" advice;
  - administrator tasks are never resumed.
- **Tool resume:** resumed media tasks go through the executor again as UNTRUSTED (permissions re-checked, file changes asked); tools without their own checkpoint are never resumed.
- **Notifications:**
  - `never` and step tasks are silent; failures notify for `on_failure` and `always`; successes only for `always`; cancellations are not announced;
  - Do Not Disturb keeps Windows quiet (the in-app toast and the Tasks page remain);
  - clicking a notification opens that task's details.
- **Retention:** finished top-level tasks older than 90 days (configurable) are deleted with their steps and events by a low-priority daily task.
- **SC-16 / NFR-PERF-008:**
  - a running coroutine is cancelled in < 1 s (`test_cancel_running_coroutine_fast`);
  - a task ignoring cancellation is forced to CANCELLED after the 3 s grace;
  - FFmpeg conversion cancel 0.05 s (Phase 13); chat Stop 5–8 ms (Phase 4).
- **UI:**
  - Running / Queued / History tabs with counts, and a "Waiting" pill with the reason;
  - Start anyway; bulk "Cancel selected (n)";
  - Retry from the drawer, with the timeline line "retried (attempt 2)";
  - history filters (result, text);
  - time left after 10 %;
  - System Monitor's "Background tasks" panel.

## Findings during this phase
1. **Fairness:** running the policy check in a worker thread let same-priority tasks reach their slot out of order (b1 before b0). The check is now synchronous (psutil reads take well under 1 ms) and skipped for light or interactive tasks.
2. **Bulk cancel selection** used "is visible", which is false whenever the page is not on screen. It now uses the row's own hidden state.
3. **Crash simulation** in the test must stop the old manager's writer first, as a real crash would; otherwise its last writes (cancelled) landed after the restart.

## Owner checks
| # | Check | Expected |
|---|---|---|
| M15-03 | Unplug below 20 % battery and ask for a long background transcription | The task shows "Waiting: battery at … % and unplugged"; plugging in starts it; Start anyway works |
| M15-04 | Index a large folder, then end JARVIS from Task Manager mid-way; start it again | "1 task(s) were interrupted…"; Resume on the Tasks page continues where it stopped |
| M15-05 | Minimise JARVIS, start a model download, wait for it to finish | A Windows notification "Done: Download …"; clicking it opens the task |
| M15-06 | Turn on Do Not Disturb (Tasks page) and let a task fail | No Windows notification; the failure is listed with its hint |
