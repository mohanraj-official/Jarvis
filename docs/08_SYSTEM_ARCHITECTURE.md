# 08 — System Architecture

## 1. Overview

JARVIS is **one Windows desktop process** (`jarvis.exe` / `python -m jarvis`) with a Qt GUI thread and a single asyncio **core thread**, plus supervised external/child processes for heavy or isolated work.

```
┌──────────────────────────── JARVIS process (normal user) ────────────────────────────┐
│                                                                                       │
│  GUI THREAD (Qt)                         CORE THREAD (one asyncio loop)               │
│  ┌──────────────────────┐   Qt signals   ┌──────────────────────────────────────────┐ │
│  │ MainWindow / Floating│◄──────────────┤ EventBus                                  │ │
│  │ Tray, Hotkey filter  │                │ ┌─────────────┐ ┌──────────────────────┐ │ │
│  │ Pages + Components   │  CoreBridge    │ │Orchestrator │ │ ConversationService  │ │ │
│  │ (ui/*)               ├──────────────►│ │ + Agents    │ │ ContextBuilder       │ │ │
│  └──────────────────────┘ run_coroutine_ │ └──────┬──────┘ └─────────┬────────────┘ │ │
│                          threadsafe      │        │ ToolCall         │ LLM calls    │ │
│                                          │ ┌──────▼──────────────────▼────────────┐ │ │
│                                          │ │ ToolExecutor ─► PermissionManager    │ │ │
│                                          │ │      │           ApprovalService ────┼─┼─► UI dialog
│                                          │ │      ▼           AuditLog            │ │ │
│                                          │ │ Tools (fs, apps, web, git, media…)   │ │ │
│                                          │ └──────────────────────────────────────┘ │ │
│                                          │ TaskManager · ModelManager · MemoryService│ │
│                                          │ VoiceService · Database (aiosqlite)       │ │
│                                          └──────────────────────────────────────────┘ │
│  Owned helper threads: aiosqlite DB thread · audio callback thread · voice DSP thread │
│  · bounded to_thread executor (max 4)                                                 │
└───────────────────────────────────────────────────────────────────────────────────────┘
          │ HTTP 127.0.0.1:11434      │ pipes (JSON lines)        │ CDP          │ argv/stdout
          ▼                           ▼                           ▼              ▼
     ollama serve              STT worker process          Edge (Playwright)  FFmpeg, Piper, git
     (managed or external)     (faster-whisper)            isolated profile   (short-lived)
                                                                           
     Elevated helper (jarvis-elevated.exe) — launched per request via UAC "runas", exits after one operation
```

## 2. Layers and dependency rules

| Layer | Packages | May import | Must not import |
|---|---|---|---|
| Presentation | `jarvis.ui` | `jarvis.ui.*`, `jarvis.core.events` types, `jarvis.contracts` | services directly (only through `ui.bridge`) |
| Application services | `jarvis.brain`, `jarvis.chat`, `jarvis.agents`, `jarvis.memory`, `jarvis.voice`, `jarvis.vision`, `jarvis.dev`, `jarvis.media`, `jarvis.tasks` | core, data, contracts, tools (via executor) | `jarvis.ui`, Qt |
| Security & tools | `jarvis.security`, `jarvis.tools` | core, data, contracts | `jarvis.ui`, agents |
| Integrations | `jarvis.integrations` (ollama, playwright, ffmpeg, piper, winrt ocr, git) | core, contracts | ui, agents |
| Core | `jarvis.core`, `jarvis.data`, `jarvis.contracts` | stdlib, pydantic | everything above |

A test (`tests/architecture/test_imports.py`) enforces these rules (NFR-MNT-002).

## 3. Source layout (target; created incrementally by phase)

```
src/jarvis/
  __main__.py            entry point → app.main()
  app.py                 bootstrap: paths, settings, logging, single-instance, runtime, UI
  services.py            composition root: builds/tears down non-UI services on the core loop
  selftest.py            `--headless --selftest` end-to-end foundation check
  contracts/             pydantic models shared across layers (tool, agent, task, event, errors)
  core/
    paths.py  config.py  logging.py  redact.py  events.py  runtime.py  procs.py  externals.py  autostart.py
    ids.py  clock.py  single_instance.py  capabilities.py  crash.py
    (error types live in contracts/errors.py; redact.py is the single redaction implementation)
  data/
    db.py  migrate.py  migrations/0001_foundation.sql …  repos/*.py
  tasks/                 TaskManager, scheduler, resource policy (core in Ph1, full in Ph15)
  brain/
    providers/base.py  providers/ollama.py  providers/openvino.py (exp.)
    model_manager.py  catalog.py (loads config/model_catalog.toml)  context.py  tokens.py  structured.py
  chat/                  ConversationService, prompt assembly, attachments
  security/              permissions.py  policy.py  approvals.py  paths_guard.py  audit.py  (reuses core/redact.py)
    elevation/           client.py (in app)  helper/ (separate executable)
  tools/                 base.py registry.py executor.py  builtin/{fs,apps,procs,sysinfo,uia,shell_templates,web,memory,vision,git,dev,image,media}.py
  integrations/          ollama_runtime.py  browser.py  ffmpeg.py  piper.py  ocr_windows.py  stt_worker/  comfyui.py
  memory/                MemoryService, indexer, retrieval
  voice/                 audio_io.py  vad.py  wakeword.py  stt_client.py  tts.py  voice_service.py
  vision/                capture.py  ocr.py  vlm.py  service.py
  dev/                   workspace.py  patches.py  templates/  git_ops.py  github.py
  media/                 image.py  av.py  imagegen.py (experimental)
  agents/                base.py  orchestrator.py  planner.py  registry.py
  diagnostics.py         built-in "System check" task (DB integrity, externals, disk)
  ui/                    (as implemented in Phase 2)
    application.py       GUI composition root: QApplication, runtime, services, shutdown
    bridge.py            CoreBridge (the only UI↔core channel)
    context.py           UiContext + UiSignals shared by pages
    app_window.py  floating.py  tray.py  hotkey.py  app_icon.py  icons.py
    page_registry.py  shortcuts_dialog.py  watchdog.py
    theme/{tokens,qss,manager,contrast}.py
    components/{basic,feedback,navigation,composer,markdown_view}.py
    pages/{common,assistant,tasks,system_monitor,settings}.py
config/
  permission_policy.toml   default permission policy (version-controlled)
  agents.toml              agent definitions
  command_templates.toml   allowlisted command templates
  model_catalog.toml       curated model catalog with sizes/licenses
```

## 4. Concurrency model (ADR-002)

| Owner | Runs | Rules |
|---|---|---|
| GUI thread | Qt event loop, widgets, painting | Never awaits, never does I/O > 1 ms; talks to core only via `CoreBridge` |
| Core thread | Single asyncio loop (`ProactorEventLoop`), all services | Only place where services' state is mutated; long CPU work must leave the loop. Daemon thread: `CoreRuntime.stop()` performs the orderly shutdown and joins it, and a failed stop can never keep the process alive (Phase 2) |
| `to_thread` executor | Short blocking calls (file I/O, psutil, pywin32, Pillow small ops) | `ThreadPoolExecutor(max_workers=4)`; tasks must be cancellable at boundaries |
| aiosqlite thread | All DB access | Owned by `Database`; one connection writer; marked daemon before start (Phase 2 fix: an unclosed connection previously blocked process exit) |
| Single-instance pipe thread | Daemon thread owned by `SingleInstance`; accepts only `focus` and invokes a callback | Callback must hand work to the GUI/core thread |
| Audio threads | PortAudio callback; voice DSP (VAD/wake word) | Push frames via `loop.call_soon_threadsafe`; never call services directly |
| Child processes | Ollama, STT worker, Piper, FFmpeg, Edge, git, elevated helper | Started only via `core.procs`; assigned to a Windows Job Object (kill-on-close); stdout/stderr read asynchronously |

**Cross-thread communication**
- UI → core: `bridge.call(coro_fn, *args) → Future` (wraps `asyncio.run_coroutine_threadsafe`), results delivered back by a Qt signal (queued connection).
- Core → UI: services publish typed events on `EventBus`; `CoreBridge` subscribes and re-emits them as one Qt signal `event(Event)`; widgets filter by topic.
- Approvals: `ApprovalService` publishes `approval.requested` and awaits an `asyncio.Future`; UI shows the dialog and resolves via `bridge.resolve_approval(id, decision)`. Timeout → deny.

## 5. Key components

| Component | Responsibility | Phase |
|---|---|---|
| `CoreRuntime` | Owns the core thread & loop; start/stop; exception handler | 1 |
| `EventBus` | Typed pub/sub, topic strings, async and sync subscribers | 1 |
| `TaskManager` | Task creation, scheduling, states, progress, cancellation, persistence | 1 (core) / 15 |
| `Database` | Connection, WAL, migrations, repositories | 1 |
| `Settings` | Typed settings, load/save, change events | 1 |
| `ProcessSupervisor` (`core.procs`) | Launch/kill child processes, Job Objects, priority, output streaming | 1 |
| `ExternalsRegistry` | Locate and version external tools | 1 / 3 / 13 |
| `CapabilityRegistry` | Truthful feature availability (installed/available/unsupported/experimental) driving UI | 1 / 2 |
| `ModelManager` + `LLMProvider` | Models, profiles, inference, resource guard | 3 |
| `ConversationService` | Messages, streaming, context assembly, persistence | 4 |
| `ToolRegistry` / `ToolExecutor` | Tool specs; the only execution path | 5 |
| `PermissionManager` / `ApprovalService` / `AuditLog` | Policy decisions, user approvals, tamper-evident log | 5 |
| `ElevationClient` + helper | UAC-elevated allowlisted operations | 6 |
| `BrowserService` | Playwright lifecycle, isolated profile | 7 |
| `MemoryService` | Memory CRUD, FTS retrieval, indexing | 8 |
| `VoiceService` | Audio pipeline state machine | 9 |
| `VisionService` | Capture, OCR, VLM | 10 |
| `DevWorkspaceService` | Workspaces, diffs, command templates, git | 11 |
| `MediaService` | FFmpeg jobs, image ops | 12–13 |
| `Orchestrator` | Routing, planning, agent loops | 14 |

## 6. Principal event flows

### 6.1 Chat message (Phase 4)
1. UI composer → `bridge.call(chat.send, conversation_id, text)`.
2. `ConversationService` stores the user message, builds context (persona + instructions + memory hits + history window), creates an `llm` task.
3. Provider streams tokens → `chat.token` events → UI appends; final message persisted with status `complete`/`cancelled`/`error`.

### 6.2 Tool-using request (Phase 5+)
1. Orchestrator asks LLM for a structured `Decision` (answer | tool_calls | delegate | plan).
2. Each proposed `ToolCall` → `ToolExecutor.execute(call, ctx)`:
   validate args (pydantic) → `PermissionManager.evaluate` → (if needed) `ApprovalService.request` with preview → run with timeout/cancel → redact → `AuditLog.append` → `ToolResult`.
3. Results go back to the LLM as `tool` messages marked with their trust level; loop ends at answer, step limit, or error.

### 6.3 Background task
`TaskManager.submit(spec)` → `QUEUED` → resource slot acquired → `RUNNING` with `progress` events → terminal state → notification. Cancellation propagates `asyncio.CancelledError` and kills child process trees.

### 6.4 Voice turn (Phase 9)
PTT/wake word → capture → VAD end → STT worker → transcript event (shown) → chat flow → reply text → Piper → playback (interruptible by barge-in).

### 6.5 Elevated operation (Phase 6)
Tool with level L3 → approval dialog with exact operation → `ElevationClient` writes a request file (operation id + args + HMAC with per-session key) → `ShellExecuteW("runas", jarvis-elevated.exe, request_path)` → Windows UAC → helper validates operation against its own compiled allowlist → executes → writes result → exits.

## 7. Data locations

| Mode | Data root | Contents |
|---|---|---|
| Development | `<repo>/data`, `<repo>/logs`, `<repo>/models` | gitignored |
| Installed | `%LOCALAPPDATA%\JARVIS\{data,logs}`; models default `%LOCALAPPDATA%\JARVIS\models` (configurable, e.g. `M:\JARVIS-models`) | per-user |
| Ollama models | `OLLAMA_MODELS` env var set by JARVIS when it manages `ollama serve` → `<models>/ollama` | |

Override: environment variable `JARVIS_HOME`.

## 8. Startup and shutdown

**Startup:** parse args → resolve paths → single-instance check → settings → logging → start core thread → migrate (stdlib sqlite3 via `to_thread`, before the async connection opens) → DB open → mark stale `RUNNING` tasks `INTERRUPTED` → capability probe (async, non-blocking) → show UI (tray first) → register hotkey.

**Shutdown ("Turn off JARVIS"):** stop accepting new tasks → stop voice (release mic) → cancel/finish tasks (grace 5 s) → close browser → unload models / stop managed Ollama (if JARVIS started it) → flush audit/DB → stop core loop → exit Qt.

## 9. Configuration sources (single source each)

| Kind | Source |
|---|---|
| Dependencies | `pyproject.toml` + `uv.lock` |
| Settings schema & defaults | `jarvis/core/config.py`; user values `data/settings.toml` |
| Permission policy defaults | `config/permission_policy.toml`; user grants table `permission_grants` |
| Command templates | `config/command_templates.toml` |
| Agents | `config/agents.toml` |
| Model catalog | `config/model_catalog.toml` |
| DB schema | `src/jarvis/data/migrations/*.sql` |
| Contracts | `src/jarvis/contracts/*.py` |
