# Project Status

| Field | Value |
|---|---|
| Last updated | 2026-11-20 |
| Current phase | **Phase 18: Packaging and release. Completed: JARVIS 1.0.0** |
| Current module | None in progress |
| Next phase | None: all 18 phases are done. Maintenance backlog in `NEXT_STEP.md` |
| Overall implementation status | MVP plus browser automation and personal memory: JARVIS chats, acts on the laptop through tools, searches and reads the web in its own Chrome window, remembers what you choose, and talks: push-to-talk or "Hey Jarvis", local speech recognition (English and Tamil) and spoken answers, and looks at the screen or images when asked (Windows OCR + a local vision model, every capture visible, password managers never captured). It also works on code projects you register: reviewed patches with backups, tests, templates and git (push asked every time). Every action is checked, approved where needed and audited; voice never approves anything. It edits images in batches (convert, resize, enhance, remove backgrounds), never overwriting originals. It converts, cuts, joins and compresses audio and video with FFmpeg, transcribes recordings, makes subtitles and summaries, and saves speech to files. Requests go to specialist agents with only their own tools, and multi-step work across agents is shown as a plan you run. Long work waits for battery and memory, resumes after a crash where it can, and notifies you as you choose. Everything read from outside (web, files, screen, listings) is marked untrusted, checked for instruction-like text and can never earn more than "allow once"; an emergency stop (`Ctrl+Alt+Shift+J` or tray) halts everything at once. Phase 17 tested it as one product: all 20 user scenarios have passing automated evidence, performance and faults were measured on the real app, and the nine defects found were fixed (`docs/REPORT_RELEASE_READINESS.md`). Version 1.0.0 installs for your user without admin rights (`JARVIS-1.0.0-setup.exe`), starts in about 3.5 s and ships every third-party licence |

## Completed
| Phase | Deliverable | Evidence |
|---|---|---|
| 0 | Audit, feasibility, docs 01–19, prompts 00–18, tracking, consistency review | `docs/`, `prompts/` |
| 1 | Foundation: environment, runtime, settings, logging, events, processes, DB, tasks, self-test | `tests/manual/phase01.md` |
| 2 | Desktop app: design system, main/floating windows, tray, hotkey, bridge, Assistant/Tasks/Monitor/Settings pages | `tests/manual/phase02.md`, `tests/manual/screenshots/` |
| 3 | AI engine: Ollama 0.40.16 (installed, models on `M:\JARVIS-models`), provider abstraction, loopback Ollama provider, runtime manager (external/managed), catalog, ModelManager, Models page, benchmarks | `tests/manual/phase03.md`, `docs/06` §0 |
| 4 | Chat: streaming Markdown answers, stop/regenerate/edit, saved and searchable conversations, context budgeting with rolling summaries, auto-titles, text/code/PDF attachments as untrusted content, prompt viewer, floating chat; ADR-024 (latency), ADR-025 (full speed while streaming) | `tests/manual/phase04.md`, `docs/06` §0.1, screenshots |
| 5 | Security core: tool contracts and registry, the single ToolExecutor pipeline, policy file with checksum and safe mode, PathGuard, decision function, approvals with dialog, hash-chained audit log, secrets via Windows Credential Manager, limits; Permissions and Activity pages; 4 read-only tools; developer Run-tool panel (ADR-026) | `tests/manual/phase05.md`, screenshots |
| 6 | Windows system agent: 31 tools (files incl. organise/undo, apps, processes, open, command templates, UI Automation, elevated helper via UAC), tool use in chat with router, action cards and inline approvals (ADR-027) | `tests/manual/phase06.md`, `docs/06` §0.2, screenshots |
| 7 | Browser automation: the installed Chrome (Edge fallback, ADR-028) with its own profile; 10 web tools (search, open, read, links, tables, screenshot, click, fill, submit, download); web policy (view-only banks and payments, sensitive fields never filled, redirects checked); Automation page | `tests/manual/phase07.md`, screenshots |
| 8 | Personal memory: memories (preference, instruction, fact, note, project) with view/edit/pin/forget; "remember …" saved directly, assistant suggestions need your yes; memory in the prompt with ids; one search over memories, chats and indexed documents (txt/md/code/PDF/Word, pausable background indexing of authorised folders); Projects page; export and delete-all; ADR-009 evaluation script | `tests/manual/phase08.md`, screenshots |
| 9 | Voice: push-to-talk (`Ctrl+Alt+Space`) and mic button; faster-whisper in a worker process (base.en English, small for Tamil); Piper British voice + Windows voices (Tamil Valluvar once installed); optional "Hey Jarvis", conversation mode, barge-in; kill switch `Ctrl+Alt+M`/tray; mic open only while needed; transcripts go through the chat composer; Voice page and overlay | `tests/manual/phase09.md`, screenshots |
| 10 | Screen & vision: capture (screen, window, area) with flash + pill on every capture; password managers / Windows Security / banking titles refused or blurred; Windows OCR (ms); qwen3-vl:2b-instruct for understanding (~40 s per new image); "what's on my screen?" tool (asked); Screenshot menu and image attachments in chat; viewer with OCR boxes | `tests/manual/phase10.md`, screenshots |
| 11 | Software development: Code page (register folders, templates python_package / fastapi_service / static_site / pyside6_app with their own tests); overview, search, symbols; patches as reviewed diffs (per-file accept, backups, revert); tests/lint/uv through command templates in the project's own environment; fix-tests loop (≤ 3 rounds, each patch asked; live qwen3:4b fixed a bug in 27 s); git (push/pull asked every time, never forced); optional GitHub with a token in Credential Manager | `tests/manual/phase11.md`, screenshots |
| 12 | Image tools: convert/compress/strip metadata, resize, rotate/flip/crop, enhance, classic 2× enlarge, background removal (ISNet, ~1 s/photo, IoU ≥ 0.989 on synthetic fixtures); batches ≤ 500 with preview, progress, cancel; never overwrites (`-jarvis`); thumbnails + before/after in chat; generation only via a user-run ComfyUI, honest answer otherwise (SC-20) | `tests/manual/phase12.md` |
| 13 | Audio & video: FFmpeg 9.0.2 (owner-approved) presets for convert/trim/extract/thumbnail/join/compress, loudness normalise; file transcription (16.5× real time base.en, 4.3× small; checkpoint/resume); SRT/VTT subtitles ≤ 2×42 chars + burn-in (SC-14 WER 3.3 %); map-reduce summaries; speech to MP3/WAV; cancel 0.05 s (SC-16); progress with ETA and transcript viewer in chat; video/music generation stated as impossible (FR-MED-008) | `tests/manual/phase13.md` |
| 14 | Multi-agent orchestration: 9 agents in `config/agents.toml` (validated at start-up); instant keyword routing (95.6 % on 68 requests; model routing measured at 78 % / 1.8 s and kept optional, ADR-037); each turn limited to its agent's tools, enforced by the executor; plan cards for multi-agent work (Run / Edit / Retry / Skip / Cancel, nothing runs before Run, steps as child tasks with verification, hand-off with trust labels, SC-19 safe); loop detection and retries; traces; Agents page | `tests/manual/phase14.md` |
| 15 | Background tasks: battery/memory policy for heavy background work (interactive never held back; Start anyway), llm + cpu_heavy memory rule, priority preemption of queued work; waiting tasks re-queued after a restart; resume from checkpoints (indexing, model downloads, media transcription; SC-17 crash test) and retry (attempt counter); notifications per task setting with Do Not Disturb, click opens the task; 90-day history cleanup; Tasks page (Running/Queued/History, filters, bulk cancel, ETA, detail drawer); System Monitor policy panel | `tests/manual/phase15.md` |
| 16 | Security hardening: injection guard (untrusted blocks that cannot be spoofed, 11 instruction signals, source named on approval cards, provenance per call); 36-case injection corpus with 0 unapproved actions; emergency stop (`Ctrl+Alt+Shift+J`/tray: tasks cancelled, approvals denied, grants revoked, child processes killed even with the core loop blocked); hypothesis fuzzing of 89 tool models, the path guard and command templates; secrets scan of logs and DB; no listening ports; privacy check; licence audit (`THIRD_PARTY_LICENSES.md`); pip-audit 0 vulnerabilities; security review with 4 Medium findings fixed | `tests/manual/phase16.md`, `scripts/security_review.md` |
| 17 | Integration and end-to-end: scenario harness through the whole app (SC-01…20, each with evidence), live-model scenarios (quality recorded apart from code faults), performance tests on the real app, fault injection (engine dies, disk full, microphone unplugged), soak harness with leak and stall tracking, UI review in both themes at 125 %; fixed a Tasks-page memory leak, SC-04 tool selection, `procs.list` races and GUI stalls, unclear outage/disk errors, the empty Agents page, unlabelled switches and the stale version | `docs/REPORT_RELEASE_READINESS.md`, `tests/manual/phase17.md` |
| 18 | Packaging and release: PyInstaller build of four programs on one runtime (ADR-039), per-user Inno Setup installer (read-only program files, upgrade keeps data, uninstall asks), About dialog with licences, GPL/LGPL texts and source offer, smoke test of the built and installed program, install → upgrade → uninstall test, start-up cut from 5.8–6.5 s to 3.5 s packaged, release notes with SHA-256 | `tests/manual/phase18.md`, `RELEASE_NOTES.md`, `build/release/` |

## Installed models (owner-approved)
| Profile | Model | Size | License | Measured |
|---|---|---|---|---|
| Balanced | qwen3:4b-instruct | 2.50 GB | Apache-2.0 | 12.7 tokens/s · first token 0.41 s · 3.1 GB RAM |
| Fast | qwen3:1.7b | 1.36 GB | Apache-2.0 | 20–26 tokens/s · first token 0.24–0.29 s · 1.9 GB RAM |

## Test status
**2026-11-27** (`pytest`, after the KI-061 fix): 2 769 passed, 1 failed (SC-06 live search, headless). After the KI-027 fallback, SC-06 runs in a visible window and passes (search → open → read, 124 s).

**2026-11-20** (`scripts\check.ps1`, version 1.0.0, soak test running alongside)
- Main run **2 755 passed, 3 failed** (28 min 28 s); timing run 8 passed, 2 failed.
  - `test_imports` rule: a helper launch used `subprocess` outside `core/procs`: **fixed**, passes.
  - `test_screen_capture_live`: the Windows lock screen was captured (session locked while away, KI-058).
  - `test_gui_stays_responsive_during_core_work` 115 ms and first token 10 s: load from the soak test; both pass alone (37 ms; 0.11 s).
  - `test_cold_start_idle_and_clean_shutdown`: source start 5.4 s under load (packaged 3.5 s, KI-052).
- Packaged build: `scripts/smoke_test_build.py` all checks pass; `scripts/installer_test.py` all 8 checks pass.
- ruff check PASS · ruff format PASS · coverage 85 %.

## Chat performance (measured, qwen3:4b-instruct)
First word 0.11 s warm (new chat) / 0.5 s (follow-up) / 6.4–7.5 s cold · 9–14 tokens/s · Stop 5–8 ms · longest GUI gap while streaming 18–30 ms.

## In progress
Nothing.

## Failed tests
- `test_cold_start_idle_and_clean_shutdown`: 3 s target not met (packaged 3.5 s, KI-052, owner decision M18-12).
- `test_screen_capture_live`: lock screen during the run (KI-058).

## Outstanding issues
See `KNOWN_ISSUES.md` (KI-001…KI-059). KI-001 (estimates) and KI-003 (iGPU unknown) are now answered by measurements:
- The iGPU is 38 % slower than the CPU, so it stays off.
- Owner checks are still pending: Phase 2 M2-01…07, Phase 3 M3-05/06, Phase 4 M4-02…07, Phase 5 M5-02…07, Phase 6 M6-02…06 (M6-03 installs 7-Zip and needs your OK) Phase 7 M7-03…06, Phase 8 M8-03…08 (M8-08 is the ADR-009 search evaluation) Phase 9 M9-03…08 (your voice: push-to-talk, kill switch, wake word over 30 min, Tamil, barge-in, conversation mode) Phase 10 M10-03…06 (SC-09 by voice, screenshot questions, exclusions, viewer) Phase 11 M11-03…06 (FastAPI project, fix loop, commit/push, optional GitHub) and Phase 12 M12-03…05 (real product photos, convert/strip, honest video answer) Phase 13 M13-03…07 (real lecture subtitles, Tamil transcript, meeting summary, WhatsApp compress, honest music/video answer) Phase 14 M14-03…06 (run a real plan, edit a plan, agent switch, model routing) and Phase 15 M15-03…06 (battery gate unplugged, resume after ending JARVIS, download notification, Do Not Disturb) and Phase 16 M16-03…05 (emergency stop hotkey, a hostile page or file, audit integrity) and Phase 17 M17-04/05 (DPI on screen, offline) and Phase 18 M18-06…12 (real install, SC-01/02/18 on the installed app, first run, About, start-up decision).

## Owner actions
- Optional quick checks in `tests/manual/phase02.md` and `tests/manual/phase03.md`.
- Optional quick checks in `tests/manual/phase04.md` (M4-02…07).
- Optional quick checks in `tests/manual/phase05.md` (M5-02…07).
- Choose authorised folders: the first-run dialog appears at the next start (KI-021).
- Decide on M6-03 (real UAC install of 7-Zip) before or after Phase 7.
- Install the real thing: `build\release\JARVIS-1.0.0-setup.exe` (check its SHA-256 first, `RELEASE_NOTES.md`), then M18-06…11.
- Decide on start-up (3.5 s vs the 3 s target, M18-12): accept, or evaluate Nuitka.
- The 8 h soak is done (2026-11-26/27, `soak_runs/full3`): no leaks, clean exit; it found KI-061 (fixed, not yet re-measured).
- Optional: publish `JARVIS-1.0.0-setup.exe` and `SHA256SUMS.txt` as a GitHub release (asked separately; not done).
- Git: Phases 0–18 are on GitHub (`mohanraj-official/Jarvis`).

## Module status overview
| Phase | Module | Status |
|---|---|---|
| 1 | Foundation | **Implemented & tested** |
| 2 | Desktop shell | **Implemented & tested** (manual owner checks pending) |
| 3 | AI model engine | **Implemented & tested** (FR-BRN-008 context summarising completed in Ph4; FR-BRN-013 optional online provider: Planned) |
| 4 | Chat | **Implemented & tested** (memory instructions in prompts: Phase 8; image attachments: Phase 10) |
| 5 | Permissions & tools | **Implemented & tested** (command templates, elevated helper and chat tool use: Phase 6; emergency stop: Phase 16) |
| 6 | Windows system agent | **Implemented & tested** (real UAC run pending M6-03; FR-SYS-010 settings P2 not built) |
| 7 | Browser automation | **Implemented & tested** (installed Chrome, Edge fallback; FR-WEB-007 saved workflows: Phase 14) |
| 8 | Memory | **Implemented & tested** (FTS5 search; FR-MEM-008 semantic search behind the ADR-009 gate) |
| 9 | Voice | **Implemented & tested** (real-microphone checks are the owner's, KI-032) |
| 10 | Screen & vision | **Implemented & tested** (qwen3-vl:2b-instruct; OCR English only) |
| 11 | Dev agent | **Implemented & tested** (qwen3:4b; GitHub tested against a mock server) |
| 12 | Image | **Implemented & tested** (ISNet background removal; AI upscale deferred; local generation skipped by owner; ComfyUI optional) |
| 13 | Audio & video | **Implemented & tested** (FFmpeg 9.0.2; synthetic speech only so far; video/music generation: Unavailable (hardware)) |
| 14 | Orchestration | **Implemented & tested** (9 agents; keyword routing 95.6 %; plans with Run/Edit/Retry/Skip/Cancel; plan run with the real model is an owner check) |
| 15 | Task manager (completion) | **Implemented & tested** (battery/memory policy, resume/retry, notifications, retention) |
| 16 | Security hardening | **Implemented & tested** (injection guard, emergency stop, fuzzing, secrets/privacy/hardening checks, licence audit; findings in `scripts/security_review.md`) |
| 17 | Integration & E2E | **Implemented & tested** (20 scenarios with evidence; perf, faults, soak harness; 9 defects fixed; cold start missed; 8 h soak done 2026-11-27, KI-061 fixed) |
| 18 | Packaging | **Implemented & tested** (v1.0.0 installer; build, smoke and installer tests; start-up 3.5 s packaged) |
