# 03 — Functional Requirements

**ID format:** `FR-<MODULE>-<NNN>`. IDs are permanent: never renumber; mark removed requirements as *Withdrawn*.
**Priority:** P0 = required for the phase to complete · P1 = should be delivered in the phase · P2 = may be deferred (record deferral in `IMPLEMENTATION_CHECKLIST.md`).
**Phase:** the phase that implements it ([17_DEVELOPMENT_ROADMAP.md](17_DEVELOPMENT_ROADMAP.md)).

Module codes: FND foundation · UI desktop · BRN AI engine · CHT chat · SEC permissions/security · SYS Windows agent · WEB browser · MEM memory · VOI voice · VIS vision · DEV dev agent · IMG image · MED audio/video · ORC orchestration · TSK tasks · PKG packaging.

## FND — Foundation (Phase 1)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-FND-001 | Project uses a single `pyproject.toml` with a lockfile (`uv.lock`) and optional dependency groups | `uv sync` reproduces the environment on a clean machine | P0 |
| FR-FND-002 | Python 3.13 x64 virtual environment managed by uv | `python --version` inside venv prints 3.13.x | P0 |
| FR-FND-003 | Central path resolution (`jarvis.core.paths`) for data, logs, models, config | No module builds paths independently; dev mode uses repo folders | P0 |
| FR-FND-004 | Typed settings schema (pydantic) persisted to `data/settings.toml` with validation and defaults | Invalid file → backup + defaults + user-visible warning | P0 |
| FR-FND-005 | Structured logging (JSON lines file + console) with rotation and secret redaction | `logs/jarvis.log` rotates at 10 MB × 5 | P0 |
| FR-FND-006 | Core runtime: one asyncio loop on a dedicated core thread with start/stop lifecycle | Clean shutdown within 5 s in tests | P0 |
| FR-FND-007 | Typed in-process event bus (publish/subscribe) usable from core and UI bridge | Unit tests for ordering and unsubscribe | P0 |
| FR-FND-008 | Minimal task runner: submit, progress, cancel, timeout, states per [14](14_TASK_EXECUTION_DESIGN.md) | Cancel of a sleeping task → `CANCELLED` in < 1 s | P0 |
| FR-FND-009 | SQLite database layer with forward-only numbered migrations and pre-migration backup | Fresh DB reaches latest schema; re-run is a no-op | P0 |
| FR-FND-010 | Environment audit script writes `data/environment.json` | Script runs read-only and completes < 30 s | P1 |
| FR-FND-011 | Single-instance guard (second launch focuses the first) | Second process exits with code 0 after signalling | P0 |
| FR-FND-012 | Test infrastructure: pytest, pytest-asyncio, pytest-qt, coverage, ruff | `uv run pytest` and `uv run ruff check` pass | P0 |
| FR-FND-013 | Crash handler logs unhandled exceptions from all threads and shows a safe error dialog | Test raises in a worker; log entry present | P0 |

## UI — Desktop application (Phase 2, extended by later phases)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-UI-001 | Main window with sidebar navigation, header (model/task status), content area | Opens < 2 s after launch on this laptop | P0 |
| FR-UI-002 | Design system: tokens (color, spacing, type, radius, motion) and reusable components | No page defines ad-hoc colors; lint test scans for hex literals outside theme | P0 |
| FR-UI-003 | Dark theme (default) and light theme, switchable at runtime | Switch without restart | P1 |
| FR-UI-004 | System tray icon with menu: Open, Floating assistant, Pause listening, Turn off JARVIS | Each item works; state reflected in icon | P0 |
| FR-UI-005 | Global hotkey (default `Ctrl+Alt+J`, configurable) toggles floating assistant | Works while other apps are focused; conflict reported if registration fails | P0 |
| FR-UI-006 | Floating assistant window: compact chat, always-on-top optional, `Esc` hides | Keyboard-only usable | P0 |
| FR-UI-007 | Minimise/close-to-tray behaviour configurable | Closing main window keeps app in tray by default | P0 |
| FR-UI-008 | Navigation shows only implemented pages; capabilities registry drives visibility | No dead nav items | P0 |
| FR-UI-009 | Toast/inline notification component and Windows notifications | Used by tasks and errors | P0 |
| FR-UI-010 | Settings page (general, appearance, hotkey, startup, data location) bound to settings schema | Changes persist and apply | P0 |
| FR-UI-011 | Empty, loading and error states for every page | Visual test checklist passes | P0 |
| FR-UI-012 | Keyboard accessibility: tab order, focus rings, shortcuts list (`Ctrl+/`) | Manual a11y checklist passes | P1 |
| FR-UI-013 | Start with Windows option (per-user Run key, no admin) | Toggle adds/removes entry | P1 |
| FR-UI-014 | System Monitor page (CPU, RAM, disk, JARVIS process, model memory) | Values refresh every 2 s without UI stalls | P1 |
| FR-UI-015 | DPI-correct rendering at 100/125/150 % | Screens checked at 125 % | P0 |

## BRN — AI model engine (Phase 3)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-BRN-001 | `LLMProvider` abstraction (chat, stream, structured output, tool calling, embeddings, list/pull/delete models, health) | Ollama provider passes the provider contract test suite | P0 |
| FR-BRN-002 | Ollama provider using its local HTTP API (`127.0.0.1:11434`) via httpx | No other host contacted | P0 |
| FR-BRN-003 | Ollama lifecycle detection: not installed / installed-not-running / running; can start `ollama serve` as a managed child | Status shown truthfully in header | P0 |
| FR-BRN-004 | Model profiles: Fast, Balanced (default), Quality, Vision, Embedding — mapped to concrete model tags in settings | Switching profile changes next request's model | P0 |
| FR-BRN-005 | Streaming token generation with cancellation | Stop button halts generation < 1 s | P0 |
| FR-BRN-006 | Structured output via JSON schema with validation and one repair retry | Invalid JSON → retry → typed error | P0 |
| FR-BRN-007 | Native tool-calling support when model supports it, JSON-schema fallback otherwise | Contract tests cover both | P0 |
| FR-BRN-008 | Context window management: token estimation, truncation strategy, summarise-older-turns | Long conversation never exceeds model context | P0 |
| FR-BRN-009 | Resource guard: only one heavy model resident; `keep_alive` control; unload on idle (default 10 min) | RAM released after idle | P0 |
| FR-BRN-010 | Model Manager page: catalog entries with size, RAM need, license, category; download with progress, cancel, verify; delete | Never two downloads at once; disk space checked first | P0 |
| FR-BRN-011 | Benchmark command measuring tokens/s, first-token latency, RAM for installed models | Results stored and shown | P1 |
| FR-BRN-012 | Inference thread cap and below-normal priority for model runner | Configurable; default 4 threads | P1 |
| FR-BRN-013 | Optional online provider interface (disabled by default, no key required for core) | Absent provider never breaks app | P2 |

## CHT — Chat and conversation (Phase 4)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-CHT-001 | Conversation view with streaming Markdown rendering (code blocks with copy) | Renders 2 000-token answers without stutter | P0 |
| FR-CHT-002 | Message input: multiline, `Enter` send, `Shift+Enter` newline, history recall | Works in main and floating windows | P0 |
| FR-CHT-003 | Stop generation button; regenerate; edit-and-resend last user message | All persist correctly | P0 |
| FR-CHT-004 | Conversations persisted (create, rename, archive, delete, search by title/content) | Survive restart | P0 |
| FR-CHT-005 | Attachments: text/code/PDF/image files (size-limited) added to context via read-only tools | PDF text extracted; images routed to Vision when available | P1 |
| FR-CHT-006 | Current model indicator and quick profile switch in the composer | Reflects actual loaded model | P0 |
| FR-CHT-007 | System prompt assembly from persona + user instructions (MEM) + context | Inspectable in "Advanced → View prompt" | P1 |
| FR-CHT-008 | Error messages for provider unavailable/timeouts with retry action | No silent failure | P0 |
| FR-CHT-009 | Export conversation as Markdown | File written to chosen path | P2 |

## SEC — Permissions, tools and security (Phases 5 and 16)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-SEC-001 | Tool registry with typed specs (name, schemas, level, risk flags, timeout) | Duplicate names rejected at startup | P0 |
| FR-SEC-002 | Central `ToolExecutor` is the only path to run tools (validate → authorise → approve → execute → audit) | Static test: no tool `run()` called outside executor | P0 |
| FR-SEC-003 | `PermissionManager` evaluates level, risk, scope (paths/apps/domains), policy and grants | Policy decision table tests pass | P0 |
| FR-SEC-004 | Approval flow with preview, "allow once / for this session / always (where permitted) / deny" | Destructive & L3 cannot be set to "always" | P0 |
| FR-SEC-005 | Authorised-locations model (workspaces) and sensitive-path denylist | Access to `C:\Windows`, credential stores, `.ssh`, browser profiles denied | P0 |
| FR-SEC-006 | Audit log (append-only, hash-chained) of every tool call and decision | Tamper test detects modification | P0 |
| FR-SEC-007 | Timeouts and cancellation enforced for every tool | Exceeding timeout → `E_TIMEOUT` | P0 |
| FR-SEC-008 | Permissions dashboard: view/revoke grants, policy, recent decisions | Revocation applies immediately | P0 |
| FR-SEC-009 | Activity Logs page: searchable audit/tool history | Filters by tool, level, outcome | P0 |
| FR-SEC-010 | No arbitrary shell tool; command execution only via allowlisted command templates | Security test attempts injection; rejected | P0 |
| FR-SEC-011 | Elevated helper: separate process launched with UAC per request, fixed operation allowlist, signed request | Unknown operation rejected by helper | P0 (Phase 6) |
| FR-SEC-012 | Prompt-injection defences: untrusted-content tagging, no tool calls derived solely from untrusted content without user confirmation | SC-19 test passes | P0 (Phase 16) |
| FR-SEC-013 | Secrets in Windows Credential Manager via keyring; never in logs, DB or prompts | Redaction tests pass | P0 |
| FR-SEC-014 | Resource limits per tool (max file size, max files per batch, max output bytes) | Exceeding → `E_RESOURCE_LIMIT` | P0 |
| FR-SEC-015 | Emergency stop: one action cancels all tasks and pauses automation | Tray + `Ctrl+Alt+Shift+J` | P0 (Phase 16) |
| FR-SEC-016 | Dependency and license audit script | Report generated, no unknown licenses | P1 (Phase 16) |

## SYS — Windows system agent (Phase 6)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-SYS-001 | List/search installed and running applications | Matches Start menu entries | P0 |
| FR-SYS-002 | Launch applications (allowlist + Start-menu resolution), focus, close gracefully | Close sends WM_CLOSE first; kill only with approval | P0 |
| FR-SYS-003 | Process inspection (CPU, RAM, path) | psutil-backed | P0 |
| FR-SYS-004 | File tools: list, read (text, size-capped), search, stat, create, write, append, copy, move, rename, mkdir | All within authorised locations | P0 |
| FR-SYS-005 | Delete via Recycle Bin by default; permanent delete only with explicit confirmation | Preview lists every item | P0 |
| FR-SYS-006 | Batch operations with preview and undo journal (moves/renames/copies) | Undo restores state in tests | P1 |
| FR-SYS-007 | System info: CPU, RAM, disks, battery, network status | Real values | P0 |
| FR-SYS-008 | Approved command templates (e.g. `git status`, `python -m pytest`) with argument validation | No free-form shell | P0 |
| FR-SYS-009 | UI Automation: list windows, inspect control tree, click/type into named controls | Works with Notepad test | P1 |
| FR-SYS-010 | Permitted settings: volume, brightness, dark/light mode, default power plan query | Each tool reversible where possible | P2 |
| FR-SYS-011 | Elevated operations via helper: winget install/uninstall by package ID, service start/stop from allowlist | UAC shown; operation logged | P1 |
| FR-SYS-012 | Open file/folder/URL with default handler (URL only http/https) | `file:`/`javascript:` rejected | P0 |

## WEB — Browser automation (Phase 7)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-WEB-001 | Playwright session using installed Edge (`msedge` channel) with isolated JARVIS profile | Never touches user's real browser profile | P0 |
| FR-WEB-002 | Navigate, read page text, extract links/tables, screenshot | Content tagged as untrusted | P0 |
| FR-WEB-003 | Web search via a free, key-less method (search-engine HTML page through the browser) with result parsing | Returns titles/URLs/snippets | P0 |
| FR-WEB-004 | Form filling from provided data with field mapping preview | Submit requires confirmation | P1 |
| FR-WEB-005 | File downloads to `Downloads\JARVIS` with confirmation, size display and type checks | Executables never auto-opened | P1 |
| FR-WEB-006 | Domain policy: allow/deny lists; block payment/credential fields from AI input | Password/card fields never filled by AI | P0 |
| FR-WEB-007 | Multi-step browser workflows with step verification (expected selector/text) | Failure stops workflow with report | P1 |
| FR-WEB-008 | Visible (headed) mode by default for transparency; headless optional | User can watch | P0 |

## MEM — Personal memory (Phase 8)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-MEM-001 | Memory items: preference, instruction, fact, note, project — CRUD | Memory page supports all ops | P0 |
| FR-MEM-002 | FTS5 search over memories, messages and indexed documents | Results < 300 ms for 10 k items | P0 |
| FR-MEM-003 | Assistant-suggested memories require user acceptance (default) | Nothing stored silently | P0 |
| FR-MEM-004 | Relevant memory retrieval injected into prompts with source attribution | Prompt view shows memory IDs | P0 |
| FR-MEM-005 | Projects: name, root path, notes; acts as authorised workspace candidate | Linked to DEV and SEC | P0 |
| FR-MEM-006 | Document indexing of chosen folders (txt, md, code, pdf, docx) incrementally, as background task | Changed files re-indexed | P1 |
| FR-MEM-007 | Export all memory (JSON + Markdown) and delete-all with confirmation | Hard delete incl. FTS rows; VACUUM | P0 |
| FR-MEM-008 | Optional semantic search with local embeddings (only if evaluation shows benefit) | ADR-009 gate | P2 |

## VOI — Voice (Phase 9)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-VOI-001 | Audio device selection (input/output) with live level meter | Device changes handled | P0 |
| FR-VOI-002 | Push-to-talk (hotkey and UI button) | Start/stop recording reliably | P0 |
| FR-VOI-003 | STT with faster-whisper in a supervised worker process | Transcript shown before sending | P0 |
| FR-VOI-004 | TTS with Piper; Windows SAPI fallback | Speak replies; stop on demand | P0 |
| FR-VOI-005 | VAD-based end-of-utterance detection | Stops ≤ 800 ms after speech ends | P0 |
| FR-VOI-006 | Wake word "Hey Jarvis" (openWakeWord), off by default, clearly indicated when listening | Tray icon + overlay show mic state | P1 |
| FR-VOI-007 | Barge-in: user speech interrupts TTS | Playback stops < 300 ms | P1 |
| FR-VOI-008 | Continuous conversation mode with idle timeout | Ends after configurable silence | P1 |
| FR-VOI-009 | Microphone kill switch (tray + hotkey); mic closed when disabled | OS mic indicator off | P0 |
| FR-VOI-010 | No audio stored by default; optional debug recording with retention | Settings switch | P0 |

## VIS — Screen and vision (Phase 10)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-VIS-001 | Screenshot of full screen, monitor, window or region (user-initiated or approved) | Saved to temp, auto-cleaned | P0 |
| FR-VIS-002 | OCR via Windows.Media.Ocr; fallback RapidOCR | Text with bounding boxes | P0 |
| FR-VIS-003 | Image understanding via local VLM profile | Answer with "may be inaccurate" notice | P1 |
| FR-VIS-004 | "What's on my screen?" composite tool (capture → OCR → optional VLM) | SC-09 passes | P1 |
| FR-VIS-005 | Screen capture is L1 but always visibly indicated; excluded windows list (password managers) | Indicator shown | P0 |

## DEV — Software development agent (Phase 11)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-DEV-001 | Workspaces: register project directories; all dev tools confined to them | Outside access denied | P0 |
| FR-DEV-002 | Codebase overview: file tree, language stats, key files, symbol search (ripgrep-style in Python) | Summary within 30 s for 5 k files | P0 |
| FR-DEV-003 | Propose edits as unified diffs; apply only after approval; backup before apply | Diff view in UI | P0 |
| FR-DEV-004 | Create projects from templates (Python package, FastAPI, static site, PySide6 app) | Template tests pass | P1 |
| FR-DEV-005 | Run approved commands (tests, linters, scripts) with timeout, output capture, cancellation | Streams output to UI | P0 |
| FR-DEV-006 | Git: status, diff, log, branch, add, commit; push/pull require confirmation | Via allowlisted git subcommands | P0 |
| FR-DEV-007 | GitHub: create repo/PR/issue via REST with user PAT in Credential Manager (optional) | Absent token → feature disabled with explanation | P2 |
| FR-DEV-008 | Debug loop: run test → read failure → propose fix → re-run (max iterations) | Stops at limit, reports | P1 |
| FR-DEV-009 | Generate docs/README/tests for selected files | Output as diff | P1 |
| FR-DEV-010 | Python environments per project via uv (create venv, add deps) with approval | Isolated from JARVIS venv | P1 |

## IMG — Image (Phase 12)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-IMG-001 | Convert, resize, crop, rotate, compress, metadata strip (Pillow) | Batch with progress | P0 |
| FR-IMG-002 | Background removal (ONNX model) | PNG with alpha | P0 |
| FR-IMG-003 | Enhancement: auto-contrast, sharpen, denoise (classic) | Before/after preview | P1 |
| FR-IMG-004 | Upscale 2× with small ONNX model | Background task | P2 |
| FR-IMG-005 | Experimental text-to-image (OpenVINO, distilled 512 px model) behind "Experimental" flag with time estimate | Labelled experimental | P2 |
| FR-IMG-006 | Optional ComfyUI backend connector (user-installed, localhost) | Detects absence honestly | P2 |
| FR-IMG-007 | Image understanding delegates to VIS | No duplicate implementation | P0 |

## MED — Audio and video (Phase 13)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-MED-001 | FFmpeg detection and version check; guided install | Status truthful | P0 |
| FR-MED-002 | Video: convert, trim, extract audio, thumbnails, concatenate, compress | Progress from FFmpeg `-progress` | P0 |
| FR-MED-003 | Audio: convert, trim, normalise, merge | Progress shown | P0 |
| FR-MED-004 | Transcription of audio/video files (reuses VOI STT worker) | Timestamped transcript | P0 |
| FR-MED-005 | Subtitle generation SRT/VTT; optional burn-in | Valid SRT | P0 |
| FR-MED-006 | Summarise audio/video via transcript | Summary with timestamps | P1 |
| FR-MED-007 | Speech synthesis to file (Piper) | WAV/MP3 output | P1 |
| FR-MED-008 | Category-D features (text-to-video, music) presented as unsupported | Honest message | P0 |

## ORC — Agent orchestration (Phase 14)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-ORC-001 | Agent definitions in `config/agents.toml` (id, role, allowed tools, max level, model profile, step limit) | Loaded and validated | P0 |
| FR-ORC-002 | Main Assistant routes requests: answer directly, call tools, or delegate to a specialist agent | Routing tests on a fixed intent set | P0 |
| FR-ORC-003 | Planner produces explicit step plans shown to user before multi-step execution | Plan editable/cancellable | P0 |
| FR-ORC-004 | Agents can only call tools via ToolExecutor with their allowlist ∩ user policy | Escalation test fails as expected | P0 |
| FR-ORC-005 | Step verification and bounded retries; max steps; loop detection | Runaway loop stopped | P0 |
| FR-ORC-006 | Agents page: list agents, enable/disable, view runs and traces | Real data | P1 |
| FR-ORC-007 | Shared run context and hand-off messages between agents recorded in task events | Trace viewable | P1 |

## TSK — Background tasks (core Phase 1, full Phase 15)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-TSK-001 | Persistent task records with states per [14](14_TASK_EXECUTION_DESIGN.md) | Survive restart | P0 |
| FR-TSK-002 | Priority queue with concurrency limits per resource class (llm, cpu-heavy, io, browser) | Two heavy tasks never run concurrently | P0 |
| FR-TSK-003 | Tasks page: live list, progress, logs, cancel, retry, pause/resume where supported | All buttons functional | P0 |
| FR-TSK-004 | Notifications on completion/failure (Windows toast + in-app) | Configurable | P0 |
| FR-TSK-005 | Interrupted tasks detected on startup; resume for checkpointed tasks | SC-17 passes | P1 |
| FR-TSK-006 | Resource monitor: pause/deny heavy tasks when on battery < 20 % or RAM available < 1.5 GB (configurable) | Policy tests pass | P1 |
| FR-TSK-007 | Task history retention and cleanup | Default 90 days | P2 |

## PKG — Packaging (Phase 18)

| ID | Requirement | Expected result | Pri |
|---|---|---|---|
| FR-PKG-001 | PyInstaller one-folder build of the app and the elevated helper | Runs on a machine without Python | P0 |
| FR-PKG-002 | Inno Setup per-user installer (no admin needed), Start menu shortcut, uninstaller that keeps user data unless chosen | Install/uninstall verified | P1 |
| FR-PKG-003 | Data in `%LOCALAPPDATA%\JARVIS` for installed builds; models path configurable | No writes to Program Files | P0 |
| FR-PKG-004 | Version info, about dialog, third-party licenses file | Licenses bundled | P0 |
| FR-PKG-005 | Smoke test script for the packaged build | Passes before release | P0 |
