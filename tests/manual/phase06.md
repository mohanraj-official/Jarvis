# Manual / measured record: Phase 6 (Windows system agent, MVP)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300 · qwen3:4b-instruct

## Environment steps
| # | Step | Result |
|---|---|---|
| M6-01 | `uv add pywinauto comtypes` (Phase 6 go-ahead) | pywinauto 0.6.9 (BSD-3), comtypes 1.5.0 (MIT), six 1.17 (MIT) |
| — | Git | Phases 0–5 pushed to `github.com/mohanraj-official/Jarvis` (private) before this phase; author = the owner's GitHub no-reply address |
| — | Side effect | One probe file `jarvis-recycle-probe.txt` was sent to the owner's Recycle Bin while verifying `SHFileOperationW` (harmless; can be emptied) |

## Verified automatically (real Windows, no mocks)
- **Files:** a real Recycle Bin delete; nothing is overwritten silently; the organise scenario runs preview → approve → verify → undo; a cancelled batch journals exactly what was moved.
- **Apps:** Windows' app list (118 apps in 0.85 s); a real Notepad launch and polite close (only when the session is unlocked and Notepad was not already open).
- **UI Automation:** typed `hello (from JARVIS) {test} 100%` into a separate test window (special characters intact), clicked its button and read the result back; a mistyped control name ("Cpy") suggests "Copy".
- **Templates:** a real `python --version` through ProcessSupervisor; 15 injection attempts rejected (`&`, `|`, `;`, `$(…)`, quotes, line breaks, `%VAR%`, leading `-` …).
- **Elevated helper:** the real helper process, run NOT elevated in dry-run mode, verifies a signed request, rejects the same request again (replay) and a tampered one, and plans winget from its fixed path. The private folder's ACL has exactly one entry (the user). A forged result is not trusted.
- **Chat with the real model** (`test_chat_tools_live.py`): see docs/06 §0.2.
  - "How much disk space and RAM am I using?" → `sys.info`, correct figures, no approval.
  - "Organise the files in … by file type" → one approved `fs.organize`, 5 files sorted, undoable.
  - A plain question uses no tools (3–6 s).

## Findings during this phase
1. **Tool definitions are expensive.** All 29 cost ~3 000 prompt tokens, about a minute to read on this CPU. A keyword router now offers only relevant tools; plain chat gets none (ADR-027).
2. **The small model took detours.** It created folders before moving, and later stopped after listing. Fixes: `fs.create_dir`/`fs.write_text` are offered only when asked for, and a high-level `fs.organize` sorts a folder in one call.
3. **"by file type" triggered window-control tools** (+1 000 tokens) because of the word "type"; the router now needs "type into", "click" or "button".
4. **Wrong figures.** The model reported free RAM as used (1.4 GB "used" of 15.6). `sys.info` now gives explicit used figures; afterwards it answered 14.4 GB used, against 14.3 actual.
5. **A crash left a chat answer "streaming" forever.** Any unexpected error now ends the answer as failed, with a trace ID (regression test added).
6. **Policy gap.** The `sys.*` allow rule would have auto-allowed opening files and URLs. The rules are narrowed, and contract tests now require every tool to have a rule and no level-2+ tool to be auto-allowed.
7. **COM thread mode.** comtypes leaves worker threads in multi-threaded mode, and the next shell call failed ("Cannot change thread mode"). Threads that are already initialised are now used as they are.
8. **Elevated PATH risk.** The helper first ran `winget` by name, so a PATH hijack could have run another winget.exe as administrator. It now uses winget's fixed location.
9. **Test window and offscreen.** The test window inherited `QT_QPA_PLATFORM=offscreen` from the UI tests and never became visible; the test now removes it.

## Screenshots
`tests/manual/screenshots/{dark,light}-assistant.png`: a real question answered with a tool (action card "Check this computer's status · Done", correct figures). Also `dark-approval.png` and the permissions and activity pages.

## Owner checks
| # | Check | Expected |
|---|---|---|
| M6-02 | Ask JARVIS: "Open Notepad" | An approval card in the chat ("Open an app"); Allow once → Notepad opens; "Always allow" would remember Notepad only |
| **M6-03** | **Real UAC test (needs your OK; installs 7-Zip ≈ 1.5 MB from winget):** ask "Install 7-Zip" | JARVIS searches (`winget_search`), shows the package and licence notice; Allow once → a Windows UAC prompt; Yes → installed. Declining UAC → "The Windows administrator prompt was declined" |
| M6-04 | Ask: "Organise my Downloads folder by file type" (after authorising Downloads as read-and-change) | A preview of every move; nothing moves until you allow; Undo on the card puts everything back |
| M6-05 | Ask: "Delete the .tmp files in <a folder>" | A preview; the files go to the Recycle Bin (restorable there) |
| M6-06 | Start JARVIS with "Run as administrator" | Any change is refused with "JARVIS is running as administrator…" |
