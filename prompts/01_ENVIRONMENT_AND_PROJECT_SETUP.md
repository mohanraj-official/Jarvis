# Phase 1 — Environment and Project Foundation

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Create the runnable project foundation: Python 3.13 environment managed by uv, package skeleton `jarvis`, settings, paths, logging, core runtime thread with asyncio loop, event bus, process supervisor, externals and capability registries, SQLite database with migrations, minimal task manager, single-instance guard, crash handling, environment audit script and the complete test infrastructure. **No UI windows and no AI in this phase** (a console entry point that starts and stops the runtime cleanly is enough).

## 2. Documentation to read first
`docs/05`, `07` (§1, §4), `08` (all), `09` (M01), `10` (§1, §3 tasks, §4), `14` (all), `15` (all), `19` (ADR-002/003/004/008/012/017/018), `IMPLEMENTATION_CHECKLIST.md` (FND, TSK-001).

## 3. Preconditions (verify, report if unmet)
- [ ] Owner approved Phase 0 and ADR-012 (phase-order adjustment).
- [ ] `uv --version` works (owner ran `winget install --id astral-sh.uv -e`). If missing, stop and ask the owner to install it.
- [ ] Git available (`git --version`).
- [ ] At least 2 GB free on M:.

## 4. Dependencies
Runtime: `pydantic>=2`, `tomli-w`, `aiosqlite`, `psutil`, `pywin32`.
Dev group: `pytest`, `pytest-asyncio`, `pytest-qt` (installed now, used from Phase 2), `pytest-cov`, `ruff`.
Do **not** add PySide6 yet unless needed for single-instance (it is not; use a named pipe/mutex via pywin32).
Record versions and licenses in `docs/07_TECHNOLOGY_STACK.md`.

## 5. Files to create
```
pyproject.toml                    (project metadata, deps, dependency groups, optional extras placeholders NOT listed until used, ruff + pytest config, markers)
uv.lock                           (generated)
.python-version                   (3.13)
src/jarvis/__init__.py            (__version__ = "0.1.0")
src/jarvis/__main__.py
src/jarvis/app.py                 (bootstrap + console mode `python -m jarvis --headless --selftest`)
src/jarvis/contracts/__init__.py  (CONTRACT_VERSION, re-exports)
src/jarvis/contracts/errors.py    (ErrorCode, ErrorInfo, JarvisError)
src/jarvis/contracts/tasks.py     (TaskSpec, TaskState, TaskSnapshot)
src/jarvis/contracts/events.py    (Event and core payloads)
src/jarvis/core/{paths,config,logging,events,runtime,procs,externals,capabilities,ids,clock,single_instance,crash}.py
src/jarvis/data/{db,migrate}.py
src/jarvis/data/migrations/0001_foundation.sql
src/jarvis/data/repos/tasks.py
src/jarvis/tasks/{manager,context,cancel}.py
scripts/audit_environment.py
scripts/check.ps1                 (ruff check, ruff format --check, pytest; prints summary)
tests/conftest.py                 (tmp data root fixture, event loop fixture, fake clock)
tests/unit/... tests/integration/... tests/architecture/test_imports.py
tests/manual/phase01.md
```
Initialise git (`git init`, first commit only if the owner agrees; never push).

## 6. Depends on
Nothing (first implementation phase).

## 7. Interfaces and contracts
Implement exactly the signatures in `docs/09` M01 and the task model in `docs/14` §1–2, error model in `docs/11` §2, DB tables `schema_migrations`, `tasks`, `task_events` from `docs/10` (without FK columns to tables that do not yet exist — see `docs/10` §4).

## 8. Implementation requirements
1. **Paths:** `resolve_paths()` honours `JARVIS_HOME`; dev mode = repo root detected by `pyproject.toml` presence; creates folders lazily; no other module builds data paths.
2. **Settings:** pydantic models with defaults and `version: int`; atomic save (write temp + `os.replace`); invalid file → rename to `settings.toml.bak-<UTC>` and publish warning event; thread-safe `SettingsStore` with change notification.
3. **Logging:** JSON-lines file handler `logs/jarvis.log` (RotatingFileHandler 10 MB × 5) + concise console handler; redaction filter (patterns in `docs/12` §8) applied to message and extra fields; logger per module.
4. **Runtime:** `CoreRuntime` starts a non-daemon thread running a `ProactorEventLoop`; loop exception handler logs and publishes `app.state` error; `stop()` cancels all tasks, awaits with timeout, shuts down `to_thread` executor (`ThreadPoolExecutor(max_workers=4)` set as default executor), closes loop.
5. **EventBus:** topic glob subscriptions, sync and async handlers, `publish()` thread-safe (schedules onto core loop), handler exceptions isolated and logged; ordering preserved per publisher thread.
6. **ProcessSupervisor:** `asyncio.create_subprocess_exec` with `CREATE_NO_WINDOW`, priority class, Windows **Job Object** with `KILL_ON_JOB_CLOSE` (pywin32 `win32job`); async line reading; timeout; `kill_tree`; never `shell=True`.
7. **Externals:** detect `git`, `ollama`, `ffmpeg` (path + version) with caching; returns `ExternalInfo(found, path, version, error)`.
8. **Capabilities:** registry of `Capability(id, status: available|not_installed|unavailable_hardware|experimental|planned, detail)`; publishes `capability.changed`.
9. **Database:** aiosqlite; PRAGMAs per `docs/10` §1; migration runner with checksums, transaction per file, backup before pending migrations (keep 5), refuse on checksum mismatch.
10. **TaskManager (core):** submit/cancel/get/list; states + validated transition table; resource-class slots; progress throttling (4 Hz); timeouts; parent/child cascade; persistence to `tasks`/`task_events`; on startup mark non-terminal tasks `interrupted`.
11. **Single instance:** named mutex `Local\JARVIS-<user SID>`; second instance sends "focus" via a current-user-only named pipe and exits 0.
12. **Crash handling:** `sys.excepthook`, `threading.excepthook`, loop exception handler → log with `trace_id`; console mode prints a safe message.
13. **Audit script:** produces `data/environment.json` (OS, CPU, cores, RAM total/available, GPU names, NPU present, disks, Python, externals) using read-only calls; completes < 30 s.
14. **`python -m jarvis --headless --selftest`:** starts runtime, opens DB, runs migrations, runs a 1 s demo task with progress, cancels a second task, prints a JSON summary, shuts down cleanly with exit code 0.

## 9. UI/UX
None this phase.

## 10. Security
- No `shell=True` anywhere (add a test that greps `src/` for it).
- Redaction tests for logs.
- Data/log folders created under the resolved root only.
- Named pipe ACL restricted to current user.

## 11. Error handling
Corrupt settings; migration failure (rollback + restore backup); DB locked (`busy_timeout`); subprocess not found (`E_UNAVAILABLE`); subprocess timeout (`E_TIMEOUT`, tree killed); handler exceptions in EventBus; task function raising (`E_INTERNAL` with trace_id).

## 12. Async requirements
Exactly one asyncio loop (core thread). Verify with a test that `asyncio.get_running_loop()` inside services is the runtime loop. No `asyncio.run()` calls except in tests/scripts.

## 13. Unit tests (minimum)
paths resolution (env override, dev detection) · settings load/save/corrupt/atomic · redaction · event bus (glob, unsubscribe, error isolation, cross-thread publish) · task transition table (every allowed and forbidden transition) · progress throttling · ids are time-ordered · capability registry events.

## 14. Integration tests
migrations on empty DB + idempotent re-run + checksum mismatch refusal + backup created · TaskManager cancel of: sleeping coroutine, real subprocess (`python -c "import time; time.sleep(60)"`) with tree kill < 3 s, timeout · interrupted-on-startup · Job Object kills child when parent process exits (spawn helper script) · single-instance second process exits 0 · `--headless --selftest` exit code 0 · architecture import test.

## 15. Acceptance criteria
- FR-FND-001…013 and FR-TSK-001 (core part) marked **Implemented & tested** with evidence.
- `uv run ruff check .` clean; `uv run pytest -q` all pass; coverage ≥ 80 % for `core`, `data`, `tasks`.
- `uv run python -m jarvis --headless --selftest` prints summary and exits 0 within 10 s.
- `scripts/audit_environment.py` writes valid `data/environment.json`.

## 16. Documentation updates
`docs/07` (exact versions), `docs/16` (verified commands), `docs/10` (if schema details changed), status files, `CHANGELOG.md`, `IMPLEMENTATION_CHECKLIST.md`, `NEXT_STEP.md` → Phase 2.

## 17. Completion report
Use the format in `prompts/00_MASTER_ORCHESTRATION.md` §7.
