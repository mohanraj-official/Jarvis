# Phase 6 — Windows System Agent

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Give JARVIS real, safe control of the laptop: application, process, file, system-info, command-template, UI-Automation and elevated (UAC helper) tools — all through the Phase 5 executor — and enable the **single-agent tool loop** in chat so natural-language requests ("open VS Code", "organise Downloads by type") become validated tool calls with previews and approvals. This completes the **MVP**.

## 2. Documentation to read
`docs/09` M06, `11` (all), `12` (all, esp. §2, §3, §5), `14` §4, §8, `02` SC-02…05, SC-15, `19` ADR-010/011, checklist SYS, SEC-011.

## 3. Preconditions
- [ ] Phases 1–5 *Completed*; tests pass; authorised locations configured.

## 4. Dependencies
`pywinauto` (BSD-3), `comtypes` (MIT); `pywin32`, `psutil` already present. `send2trash` is **not** needed (use `SHFileOperationW` with `FOF_ALLOWUNDO` via pywin32).

## 5. Files
```
src/jarvis/tools/builtin/{fs_write,apps,procs,sysinfo,open,cmd_templates,uia}.py
src/jarvis/tools/builtin/elevated.py           (client-side tools calling ElevationClient)
src/jarvis/security/elevation/{client,protocol}.py
src/jarvis/security/elevation/helper/__main__.py   (separate entry point `jarvis-elevated`; no imports from jarvis.ui/brain)
src/jarvis/tools/undo.py                        (undo journal for move/rename/copy batches)
config/command_templates.toml                   (git status/diff/log, python -m pytest, uv run …, explorer /select, etc.)
src/jarvis/agents/single_loop.py                (interim tool loop used by chat; replaced/wrapped by orchestrator in Ph14)
src/jarvis/agents/prompts/system_tools.md
tests/unit/tools/*, tests/integration/test_system_tools.py, tests/security/test_elevation.py, tests/manual/phase06.md
```

## 6. Depends on
Phase 5 executor/policy/approvals/audit; Phase 4 chat (action cards); Phase 3 structured output/tool calling; Phase 1 ProcessSupervisor.

## 7. Interfaces
Tool list and levels exactly per `docs/09` M06 and matrix `docs/12` §2. Elevation protocol per `docs/12` §5.

## 8. Implementation requirements
1. **Files:** all paths through PathGuard; `fs.write_text` refuses to overwrite without `overwrite=true` + preview; batch ops (`fs.move` with list) preview every item, write undo journal, support pause/cancel (`pausable=True`), max 500 items.
2. **Delete:** Recycle Bin via `SHFileOperationW(FO_DELETE, FOF_ALLOWUNDO|FOF_NOCONFIRMATION|FOF_SILENT)`; `fs.delete_permanent` separate tool, ask every time.
3. **Apps:** index Start-menu `.lnk`/AppX entries (`shell:AppsFolder` via pywin32/COM) into a cache; launch by resolved target (never by free-form command line); allowlist for silent launch; `apps.close` sends WM_CLOSE to top-level windows of the process and waits 5 s; force kill = `procs.kill` (separate approval).
4. **Processes / system info:** psutil (CPU per core, RAM, disks, battery, network up/down status); no admin needed.
5. **Open:** `sys.open_path` (ShellExecute "open" only for paths inside scope; executables `.exe/.bat/.cmd/.ps1/.vbs/.js/.msi/.lnk` require explicit approval each time), `sys.open_url` (http/https only).
6. **Command templates:** load and validate `config/command_templates.toml`; args validated by regex/enum/path-in-workspace; executed via ProcessSupervisor without shell; output streamed and capped.
7. **UI Automation:** `uia.list_windows`, `uia.inspect` (control tree depth-limited), `uia.click` (by automation id/name/control type), `uia.type_text` (into a focused, identified edit control); per target-app approval; refuse elevated target windows (UIPI) with clear error.
8. **Elevated helper:** separate entry point; HMAC-signed request with per-session key (file ACL current user), nonce + 2 min freshness; compiled allowlist: `winget_install`, `winget_uninstall` (package ID regex, `--accept-source-agreements` only after owner sees the agreement notice in the approval), `service_control` for an allowlist defined in helper code; launched via `ShellExecuteW runas`; result JSON; helper timeout 10 min; every step audited.
9. **Single-agent tool loop (interim):** in chat, model returns `Decision` (answer | tool_calls | ask_user); executor runs calls; results (trust-labelled) fed back; limits: 6 steps, 12 tool calls; tool specs exposed = registry ∩ policy ∩ capabilities; action cards in chat show progress, previews, approvals, results; user can cancel the whole turn.
10. Settings controls (`sys.set_volume`, theme) are P2 — implement only if time remains; record status.

## 9. UI/UX
Action cards (tool icon, title, status, expandable args/results); preview list virtualised; undo button on completed reversible batches; first-run hint showing examples that work now.

## 10. Security
Elevation test suite: unsigned/stale/replayed/unknown-op/invalid-arg requests rejected by helper; JARVIS refuses automation tools if itself elevated; command-template injection attempts (`&`, `|`, `;`, `$(`, quotes, newline) rejected; executables never auto-launched from Downloads without approval.

## 11. Error handling
File locked/in use (`E_CONFLICT` with process hint if detectable); path not found; insufficient permissions (OS) → `E_PERMISSION_DENIED` with explanation; UAC declined → `E_USER_REJECTED`; winget missing/failure → `E_EXTERNAL` with output excerpt; UIA control not found → `E_NOT_FOUND` with nearest matches.

## 12. Async
All Win32/COM/pywinauto calls via `to_thread` with COM initialised per worker thread (`CoInitializeEx`), chunked for batches; UI responsive during 500-file batch (stall test).

## 13. Unit tests
template validation; app index parsing; undo journal round-trip; Recycle-Bin call wrapper (mocked); decision schema parsing; loop limits.

## 14. Integration tests
temp-folder organise scenario with preview → approve → verify → undo; launch & close Notepad; UIA type into Notepad (`manual` if CI-less); `cmd.run_template` python version; elevated helper protocol tests with helper run **non-elevated** in test mode (signature/allowlist logic), plus one manual UAC run (`winget install` of a small approved package, owner-approved) recorded in `tests/manual/phase06.md`; scripted-LLM SC-02, SC-03, SC-04, SC-05.

## 15. Acceptance criteria
FR-SYS-001…009, 011, 012 (010 P2), FR-SEC-011 with evidence; SC-02…05 and SC-15 pass; MVP milestone recorded.

## 16. Documentation
`docs/12` command templates & allowlists, `docs/09` final tool list, `docs/18` UIA limitations observed, status files, checklist, `NEXT_STEP.md` → Phase 7.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
