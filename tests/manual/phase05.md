# Manual / measured record: Phase 5 (permission and tool execution engine)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300

## Environment steps
| # | Step | Result |
|---|---|---|
| M5-01 | `uv add "keyring>=25"` (part of the Phase 5 go-ahead) | keyring 25.7.0 (MIT); backend `WinVaultKeyring` = Windows Credential Manager. New sub-dependencies: jaraco.classes/context/functools (MIT), more-itertools (MIT), pywin32-ctypes (BSD-3) |
| — | Downloads | None |
| — | Git | First local commit `617fd71` (Phases 0–4) made before this phase, with the owner's OK. Author "Rajan <rajan@jarvis.local>", set for this repository only. `.gitattributes` pins line endings. Nothing pushed |

## What was verified automatically
- **Executor pipeline (real DB, TaskManager, audit log):**
  - allow inside authorised folders; deny sensitive files and paths;
  - ask outside authorised folders, with *Allow once* only;
  - session and always grants, revoke, and persistence across a restart;
  - approval timeout means deny; cancelling a waiting call withdraws its dialog;
  - other tasks keep running while an approval waits;
  - strict validation (no type coercion), timeouts, output truncation and the read size limit;
  - secrets are redacted from `tool_calls` and the audit log.
- **PathGuard against real Windows paths:** a junction inside an authorised folder pointing to `C:\Windows` is resolved and denied. A real 8.3 short name is expanded, and `C:\PROGRA~1\…` is still denied. ADS, UNC, device paths, `..`, trailing dots and spaces, and case variants are all covered.
- **Audit log:** 1 000 entries verify; UPDATE and DELETE are blocked by triggers. After dropping a trigger and editing entry 500, `verify()` reports entry 500 as changed.
- **Static rules:** only `tools/executor.py` calls `Tool.run` (exactly once); no tool accepts a raw command string; `security` and `tools` respect the layer rules; no code writes the policy file.
- **UI against the real executor:** the dialog offers only the permitted buttons; Deny is the default; Enter never approves a destructive action; Esc or close means deny; Allow once runs the call. The Permissions page adds, changes and removes folders and refuses `C:\Windows`. The Activity page lists calls, shows audit entries and verifies integrity. The developer panel runs `sys.info`.

## Findings during this phase
1. **Policy file bug caught by safe mode.** The first draft put `sensitive_paths` after the `[tools."…"]` tables, so TOML read them as part of the last table. JARVIS started in safe mode as designed. The file is fixed, and a test checks that the shipped policy is valid.
2. **Honesty: "use tools".** The chat persona would have told the model it can use tools as soon as the Phase 5 engine was available, although the model can't call them until Phase 6. The phrase is now tied to the Phase 6 capability, with a regression test.
3. **UI tests leaked windows.** Closed windows were never deleted, so each theme switch restyled every window from earlier tests: one test took 70 s, and the UI suite took about 145 s. With windows deleted on teardown, the suite takes 28 s.
4. **Fake-model timing.** The fake model's per-token delay relied on Windows' 1 ms timer resolution, which the leaked windows had been keeping active. Without them, `sleep(0.001)` took 15.6 ms. The fake now keeps its average delay on any timer resolution.
5. **Approval wording.** Screenshots showed a duplicated reason ("not in an authorised location. Reading outside your authorised locations.") and a countdown wrapped onto three lines. Both are fixed.

## Screenshots
`tests/manual/screenshots/dark-approval.png`, `{dark,light}-permissions.png`, `{dark,light}-activity.png`, rendered with `uv run python scripts/ui_snapshots.py` (a temporary data folder with one authorised folder, three tool calls and one declined approval).

## Owner checks (pending, optional)
| # | Check | Expected |
|---|---|---|
| M5-02 | Start JARVIS normally | The "Which folders may JARVIS use?" dialog appears once; ticked folders show on Permissions (`Ctrl+5`) |
| M5-03 | Settings → Advanced → Developer tools → `fs.list` on one of your folders | A listing; a row appears on Activity (`Ctrl+6`) as "Done · Allowed by policy" |
| M5-04 | Run `fs.read_text` on a file outside your folders, then click Deny | An approval window with *Allow once* and *Deny*; Activity shows "Denied · You declined" |
| M5-05 | Run `fs.read_text` on `C:\Windows\win.ini` | Denied immediately, no window ("protected system or private location") |
| M5-06 | Activity → Verify integrity | "Intact · N entries" |
| M5-07 | Windows Credential Manager → Windows Credentials | No `jarvis:` entries yet; nothing stores secrets until a later phase needs one |
