# Project Status

| Field | Value |
|---|---|
| Last updated | 2026-11-19 |
| Current phase | **Phase 6: Windows system agent. Completed: MVP reached** |
| Current module | None in progress |
| Next phase | Phase 7: Browser automation (see `NEXT_STEP.md`) |
| Overall implementation status | MVP: JARVIS chats, and acts on the laptop through tools (files with undo, apps, processes, commands, window control, administrator installs via UAC), every action checked, approved where needed and audited. Browser, memory, voice and vision are still planned |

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

## Installed models (owner-approved)
| Profile | Model | Size | License | Measured |
|---|---|---|---|---|
| Balanced | qwen3:4b-instruct | 2.50 GB | Apache-2.0 | 12.7 tokens/s · first token 0.41 s · 3.1 GB RAM |
| Fast | qwen3:1.7b | 1.36 GB | Apache-2.0 | 20–26 tokens/s · first token 0.24–0.29 s · 1.9 GB RAM |

## Test status (last run 2026-11-19, `scripts\check.ps1`)
- Unit 301 · architecture 690 · integration 133 · contract 88 · security 24 · UI 187 → **1 423 passed, 0 failed, 0 skipped**, including 19 live tests on the real model and the real desktop (they skip with a reason when Ollama is missing or Windows is locked).
- Wall-clock pass without coverage: real-model 1 100-token stream, longest GUI gap 20 ms.
- ruff check PASS · ruff format PASS · coverage 86 %.
- `python -m jarvis --headless --selftest` → ok (v0.6.0).

## Tool use in chat (measured, qwen3:4b-instruct)
"How much disk space and RAM…" 22–40 s (correct figures) · "Organise … by file type" 25–57 s (one approved call) · plain chat 3–6 s.

## Chat performance (measured, qwen3:4b-instruct)
First word 0.11 s warm (new chat) / 0.5 s (follow-up) / 6.4–7.5 s cold · 9–14 tokens/s · Stop 5–8 ms · longest GUI gap while streaming 18–30 ms.

## In progress
Nothing.

## Failed tests
None.

## Outstanding issues
See `KNOWN_ISSUES.md` (KI-001…KI-026). KI-001 (estimates) and KI-003 (iGPU unknown) are now answered by measurements:
- The iGPU is 38 % slower than the CPU, so it stays off.
- Owner checks are still pending: Phase 2 M2-01…07, Phase 3 M3-05/06, Phase 4 M4-02…07, Phase 5 M5-02…07 and Phase 6 M6-02…06 (optional; M6-03 installs 7-Zip and needs your OK).

## Owner actions
- Optional quick checks in `tests/manual/phase02.md` and `tests/manual/phase03.md`.
- Optional quick checks in `tests/manual/phase04.md` (M4-02…07).
- Optional quick checks in `tests/manual/phase05.md` (M5-02…07).
- Choose authorised folders: the first-run dialog appears at the next start (KI-021).
- Decide on M6-03 (real UAC install of 7-Zip) before or after Phase 7.
- Phase 7 needs no model downloads; one dependency (`playwright`, Apache-2.0) using the installed Edge.
- Git: Phases 0–5 are on GitHub (`mohanraj-official/Jarvis`). Phase 6 is not committed yet.

## Module status overview
| Phase | Module | Status |
|---|---|---|
| 1 | Foundation | **Implemented & tested** |
| 2 | Desktop shell | **Implemented & tested** (manual owner checks pending) |
| 3 | AI model engine | **Implemented & tested** (FR-BRN-008 context summarising completed in Ph4; FR-BRN-013 optional online provider: Planned) |
| 4 | Chat | **Implemented & tested** (memory instructions in prompts: Phase 8; image attachments: Phase 10) |
| 5 | Permissions & tools | **Implemented & tested** (command templates, elevated helper and chat tool use: Phase 6; emergency stop: Phase 16) |
| 6 | Windows system agent | **Implemented & tested** (real UAC run pending M6-03; FR-SYS-010 settings P2 not built) |
| 7 | Browser automation | Planned (next) |
| 8 | Memory | Planned |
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
