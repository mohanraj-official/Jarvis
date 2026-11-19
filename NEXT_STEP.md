# Next Step

## Phase 6: Windows system agent (completes the MVP)
Prompt: [prompts/06_WINDOWS_SYSTEM_AGENT.md](prompts/06_WINDOWS_SYSTEM_AGENT.md)

### Goal
Let JARVIS act on the laptop, safely, through the Phase 5 executor:
- **Files:** write, create folders, copy, move and rename with a preview and an undo journal; delete via the Recycle Bin; permanent delete as a separate tool that asks every time. Batches are limited to 500 items and can be paused or cancelled.
- **Apps and processes:** find installed apps from the Start menu and launch them by their real target (never a free-form command line); close apps politely; force-kill as a separate tool that asks every time.
- **Command templates:** a fixed list such as `git status`, `pytest` and `explorer /select`, with typed and validated parameters. There is still no shell.
- **UI Automation** for simple, approved clicks and typing in a named app.
- **Elevated helper:** a separate small program started with a Windows UAC prompt for each operation (winget install/uninstall, allowlisted services), with signed requests. JARVIS itself never runs as administrator.
- **Tool use in chat:** "open VS Code" or "organise my Downloads by type" become validated tool calls, with action cards and the approval cards from Phase 5.

### Prerequisites
- [x] Phases 1–5 completed; `scripts\check.ps1` passes.
- [ ] Owner go-ahead. New dependencies: `pywinauto` (BSD-3) and `comtypes` (MIT). No model downloads.
- [ ] Authorised locations chosen: the first-run dialog appears the next time you start JARVIS (or use Permissions → Add folder).

### Acceptance criteria
- Tool list and levels per `docs/09` M06 and the `docs/12` §2 matrix; every tool passes the contract suite.
- SC-02…05 and SC-15 demonstrated with the real model, including previews, approvals, undo and the audit trail.
- The elevated helper refuses anything outside its compiled-in allowlist, stale or reused requests, and bad signatures (tests).
- `scripts\check.ps1` passes; status files updated; completion report delivered.

### How to start
Say **START NEXT MODULE**, or in a new session paste `prompts/00_MASTER_ORCHESTRATION.md` and then say **START NEXT MODULE**.
