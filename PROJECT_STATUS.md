# Project Status

| Field | Value |
|---|---|
| Last updated | 2026-11-19 |
| Current phase | **Phase 4: Chat and conversation. Completed** |
| Current module | None in progress |
| Next phase | Phase 5: Permission and tool execution engine (see `NEXT_STEP.md`) |
| Overall implementation status | Foundation, desktop shell, local AI engine and chat implemented and tested. No tool execution yet (JARVIS can talk, not act) |

## Completed
| Phase | Deliverable | Evidence |
|---|---|---|
| 0 | Audit, feasibility, docs 01–19, prompts 00–18, tracking, consistency review | `docs/`, `prompts/` |
| 1 | Foundation: environment, runtime, settings, logging, events, processes, DB, tasks, self-test | `tests/manual/phase01.md` |
| 2 | Desktop app: design system, main/floating windows, tray, hotkey, bridge, Assistant/Tasks/Monitor/Settings pages | `tests/manual/phase02.md`, `tests/manual/screenshots/` |
| 3 | AI engine: Ollama 0.40.16 (installed, models on `M:\JARVIS-models`), provider abstraction, loopback Ollama provider, runtime manager (external/managed), catalog, ModelManager, Models page, benchmarks | `tests/manual/phase03.md`, `docs/06` §0 |
| 4 | Chat: streaming Markdown answers, stop/regenerate/edit, saved and searchable conversations, context budgeting with rolling summaries, auto-titles, text/code/PDF attachments as untrusted content, prompt viewer, floating chat; ADR-024 (latency), ADR-025 (full speed while streaming) | `tests/manual/phase04.md`, `docs/06` §0.1, screenshots |

## Installed models (owner-approved)
| Profile | Model | Size | License | Measured |
|---|---|---|---|---|
| Balanced | qwen3:4b-instruct | 2.50 GB | Apache-2.0 | 12.7 tokens/s · first token 0.41 s · 3.1 GB RAM |
| Fast | qwen3:1.7b | 1.36 GB | Apache-2.0 | 20–26 tokens/s · first token 0.24–0.29 s · 1.9 GB RAM |

## Test status (last run 2026-11-19, `scripts\check.ps1`)
- Unit 207 · architecture 463 · integration 91 · contract 21 · UI 162 → **944 passed, 0 failed, 0 skipped**, including 14 live tests against the real Ollama models (they skip with a reason when Ollama isn't available).
- Wall-clock pass without coverage: real-model 1 100-token stream, longest GUI gap 22 ms.
- ruff check PASS · ruff format PASS · coverage 85 %.
- `python -m jarvis --headless --selftest` → ok (v0.4.0).

## Chat performance (measured, qwen3:4b-instruct)
First word 0.11 s warm (new chat) / 0.5 s (follow-up) / 6.4–7.5 s cold · 9–14 tokens/s · Stop 5–8 ms · longest GUI gap while streaming 18–30 ms.

## In progress
Nothing.

## Failed tests
None.

## Outstanding issues
See `KNOWN_ISSUES.md` (KI-001…KI-017). KI-001 (estimates) and KI-003 (iGPU unknown) are now answered by measurements:
- The iGPU is 38 % slower than the CPU, so it stays off.
- Owner checks are still pending: Phase 2 M2-01…07, Phase 3 M3-05/06 and Phase 4 M4-02…07 (optional).

## Owner actions
- Optional quick checks in `tests/manual/phase02.md` and `tests/manual/phase03.md`.
- Optional quick checks in `tests/manual/phase04.md` (M4-02…07).
- Phase 5 needs no downloads; one small dependency (`keyring`, MIT).
- Git: a local repository exists with no commits yet. Committing needs your OK.

## Module status overview
| Phase | Module | Status |
|---|---|---|
| 1 | Foundation | **Implemented & tested** |
| 2 | Desktop shell | **Implemented & tested** (manual owner checks pending) |
| 3 | AI model engine | **Implemented & tested** (FR-BRN-008 context summarising completed in Ph4; FR-BRN-013 optional online provider: Planned) |
| 4 | Chat | **Implemented & tested** (memory instructions in prompts: Phase 8; image attachments: Phase 10) |
| 5 | Permissions & tools | Planned (next) |
| 6 | Windows system agent | Planned |
| 7 | Browser automation | Planned |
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
