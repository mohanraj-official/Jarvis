# Project Status

| Field | Value |
|---|---|
| Last updated | 2026-11-19 |
| Current phase | **Phase 7: Browser automation. Completed** |
| Current module | None in progress |
| Next phase | Phase 8: Personal memory (see `NEXT_STEP.md`) |
| Overall implementation status | MVP plus browser automation: JARVIS chats, acts on the laptop through tools, and searches and reads the web in its own Chrome window. Every action is checked, approved where needed and audited. Memory, voice and vision are still planned |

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

## Installed models (owner-approved)
| Profile | Model | Size | License | Measured |
|---|---|---|---|---|
| Balanced | qwen3:4b-instruct | 2.50 GB | Apache-2.0 | 12.7 tokens/s · first token 0.41 s · 3.1 GB RAM |
| Fast | qwen3:1.7b | 1.36 GB | Apache-2.0 | 20–26 tokens/s · first token 0.24–0.29 s · 1.9 GB RAM |

## Test status (last run 2026-11-19, `scripts\check.ps1`)
- Unit 335 · architecture 716 · integration 142 · contract 116 · security 25 · UI 189 → **1 523 passed, 0 failed, 0 skipped**, including 27 live tests (real model, real desktop, real Chrome); they skip with a reason when something is missing or Windows is locked.
- Wall-clock pass without coverage: real-model 1 100-token stream, longest GUI gap 27 ms.
- ruff check PASS · ruff format PASS · coverage 86 %.

## Chat performance (measured, qwen3:4b-instruct)
First word 0.11 s warm (new chat) / 0.5 s (follow-up) / 6.4–7.5 s cold · 9–14 tokens/s · Stop 5–8 ms · longest GUI gap while streaming 18–30 ms.

## In progress
Nothing.

## Failed tests
None.

## Outstanding issues
See `KNOWN_ISSUES.md` (KI-001…KI-029). KI-001 (estimates) and KI-003 (iGPU unknown) are now answered by measurements:
- The iGPU is 38 % slower than the CPU, so it stays off.
- Owner checks are still pending: Phase 2 M2-01…07, Phase 3 M3-05/06, Phase 4 M4-02…07, Phase 5 M5-02…07, Phase 6 M6-02…06 (M6-03 installs 7-Zip and needs your OK) and Phase 7 M7-03…06 (optional).

## Owner actions
- Optional quick checks in `tests/manual/phase02.md` and `tests/manual/phase03.md`.
- Optional quick checks in `tests/manual/phase04.md` (M4-02…07).
- Optional quick checks in `tests/manual/phase05.md` (M5-02…07).
- Choose authorised folders: the first-run dialog appears at the next start (KI-021).
- Decide on M6-03 (real UAC install of 7-Zip) before or after Phase 7.
- Phase 8 may need a small embedding model download (size, RAM and licence shown first).
- Git: Phases 0–6 are on GitHub (`mohanraj-official/Jarvis`). Phase 7 is not committed yet.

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
| 8 | Memory | Planned (next) |
| 9 | Voice | Planned |
| 10 | Screen & vision | Planned (vision model not downloaded yet) |
| 11 | Dev agent | Planned |
| 12 | Image | Planned (generation: Experimental; large models: Unavailable (hardware)) |
| 13 | Audio & video | Planned (video/music generation: Unavailable (hardware)) |
| 14 | Orchestration | Planned |
| 15 | Task manager (completion) | Planned |
| 16 | Security hardening | Planned |
| 17 | Integration & E2E | Planned |
| 18 | Packaging | Planned |
