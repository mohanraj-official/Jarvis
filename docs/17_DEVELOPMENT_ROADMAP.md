# 17 — Development Roadmap

One phase = one bounded milestone, implemented with its prompt in `prompts/NN_*.md` (prompt number = phase number). A phase starts only when its prerequisites are **verified** complete in `PROJECT_STATUS.md` (tests passing, not just claimed).

## Dependency-order adjustments vs. the master prompt (ADR-012)
1. **Task-execution core moves into Phase 1.** Model downloads (Ph3), streaming chat (Ph4) and file batches (Ph6) need cancellable background work before Phase 15. Phase 15 adds the persistent queue UI, resource policy, resume and notifications.
2. **Database layer and migrations move into Phase 1.** Conversations (Ph4) and audit (Ph5) need persistence before the Memory phase (Ph8). Memory features still arrive in Phase 8.
3. **Elevated helper is built in Phase 6** (first L3 tools) using the Phase 5 approval flow.
4. Order of phases is otherwise unchanged.

## Phases

| Phase | Name | Prompt | Prerequisites | Completion criteria (summary) | Est. sessions |
|---|---|---|---|---|---|
| 0 | Environment audit & architecture | (this package) | — | Docs, prompts, status files, consistency review | 1 |
| 1 | Foundation, config, tests | `01_ENVIRONMENT_AND_PROJECT_SETUP.md` | User installs uv; Phase 0 approved | FR-FND-001…013 pass; `uv run pytest` green; git repo initialised | 1–2 |
| 2 | Desktop shell & design system | `02_DESKTOP_APPLICATION.md` | Ph1 | Window, tray, hotkey, floating window, settings, monitor, components; UI-stall test | 2–3 |
| 3 | Local AI model engine | `03_AI_MODEL_ENGINE.md` | Ph1–2; user installs Ollama | Provider contract, Model Manager, first model benchmarked, feasibility doc updated with measurements | 2 |
| 4 | Chat & conversation | `04_CHAT_AND_CONVERSATION.md` | Ph3 | Streaming chat, persistence, stop/regenerate, attachments (text/PDF) | 2 |
| 5 | Permissions & tool engine | `05_PERMISSION_AND_TOOL_ENGINE.md` | Ph4 | Registry, executor pipeline, policy, approvals UI, audit, Permissions & Activity pages, first L1 tools | 2–3 |
| 6 | Windows system agent | `06_WINDOWS_SYSTEM_AGENT.md` | Ph5 | File/app/process/sysinfo tools, command templates, UIA basics, elevated helper; chat can use tools (single-agent tool loop) | 3 |
| 7 | Browser automation | `07_BROWSER_AUTOMATION.md` | Ph6 | Edge session, search/read/extract/fill/download with policy | 2 |
| 8 | Personal memory | `08_PERSONAL_MEMORY.md` | Ph5 | Memory CRUD, suggestions, FTS, projects, indexing, export/delete | 2 |
| 9 | Voice assistant | `09_VOICE_ASSISTANT.md` | Ph4 (+Ph2) | PTT, STT worker, TTS, VAD, wake word opt-in, barge-in, kill switch | 2–3 |
| 10 | Screen & vision | `10_SCREEN_AND_VISION_AGENT.md` | Ph5, Ph3 | Capture, Windows OCR, VLM describe, composite tool | 1–2 |
| 11 | Software development agent | `11_SOFTWARE_DEVELOPMENT_AGENT.md` | Ph6, Ph8 | Workspaces, overview, diffs, run templates, git, optional GitHub | 3 |
| 12 | Image processing & generation | `12_IMAGE_GENERATION.md` | Ph5, Ph15-core(Ph1) | Pillow ops, background removal, experimental gen behind flag | 2 |
| 13 | Audio & video | `13_AUDIO_AND_VIDEO.md` | Ph9 (STT), Ph5 | FFmpeg ops, transcription, subtitles, summaries | 2 |
| 14 | Multi-agent orchestration | `14_AGENT_ORCHESTRATION.md` | Ph6–13 (agents only for completed modules) | agents.toml, router, planner, limits, Agents page | 2–3 |
| 15 | Background task manager | `15_BACKGROUND_TASK_MANAGER.md` | Ph1 core + Ph14 | Persistent queue, resource policy, resume, notifications, full Tasks page | 2 |
| 16 | Security hardening | `16_SECURITY_AND_HARDENING.md` | Ph5–15 | Injection corpus, emergency stop, license audit, threat review | 2 |
| 17 | Integration & E2E | `17_INTEGRATION_AND_TESTING.md` | Ph1–16 | SC-01…SC-20 results, performance NFRs measured | 2 |
| 18 | Packaging & release | `18_PACKAGING_AND_RELEASE.md` | Ph17 | PyInstaller build, installer, smoke test, v1.0 | 1–2 |

"Est. sessions" is a rough planning aid, not a commitment.

## Milestones
- **MVP** = Phases 1–6 → daily-usable chat + system tools under permissions.
- **v0.5** = + Phases 7–10.
- **v0.8** = + Phases 11–15.
- **v1.0** = + Phases 16–18.

## Definition of Done (every phase)
All 10 quality gates ([15 §6](15_TESTING_STRATEGY.md)) evidenced; `PROJECT_STATUS.md`, `CHANGELOG.md`, `KNOWN_ISSUES.md`, `NEXT_STEP.md`, `IMPLEMENTATION_CHECKLIST.md` updated; completion report delivered in the format of `prompts/00_MASTER_ORCHESTRATION.md`.
