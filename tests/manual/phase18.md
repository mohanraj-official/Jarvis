# Manual / measured record: Phase 18 (packaging and release)

Date: 2026-11-20 · Lenovo 83UR · Windows 11 Home 26300

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M18-01 | Readiness sign-off (owner) | Signed off with "speed up start-up in Phase 18"; the 3 s target kept and measured on the built app |
| M18-02 | Build tools (owner-approved) | `pyinstaller` 6.22.3 + `pyinstaller-hooks-contrib` 2026.9 (pinned one release back: the newest was 10 days old), dev-only; also `altgraph`, `pefile`, `setuptools` |
| M18-03 | Inno Setup (owner-approved, run by Claude) | winget `JRSoftware.InnoSetup` 6.7.3, per-user; installer hash verified by winget; winget source terms and the Inno Setup licence accepted as part of the approved install |
| M18-04 | Piper in the installer (owner-approved) | Bundled as `jarvis-piper.exe` with GPL-3.0 text and a written source offer (`packaging/licenses/`) |
| M18-05 | Soak test (owner-approved) | 8 h run started 20:12, detached from the working session |

## Verified automatically
- **Build** (`scripts/build_release.ps1 -SkipTests`, right after the full check on the same code): four programs on one runtime, 530 MB folder; installer 168 MB; SHA-256 `20cf416c348e81e38da46b77472de2d08002c8a11bab7a596a3118ab8f1a3f11`.
- **Smoke test of the built folder** (`scripts/smoke_test_build.py`): layout and licences; self-test with a data folder and in installed mode (data under a redirected `%LOCALAPPDATA%\JARVIS`, database created, version 1.0.0); helpers start (speech worker, Piper, elevated helper refuses an unsigned run); the real window reaches "UI ready" and closes with exit 0 and no process left.
- **Installer test** (`scripts/installer_test.py`): 0.17.0 installs and runs → 1.0.0 installs over it and runs → a file in the data folder and the database survive → smoke test passes on the installed copy → program files are read-only → silent uninstall removes the program and its Apps entry and keeps the data.
- **Start-up** (packaged, soak test running at the same time): 3.46–3.58 s to UI ready (UI build 0.90–0.96 s); first launch of new files 7.5 s. Before this phase: 5.75–6.52 s (UI build 2.8–3.7 s).

| Start-up change | Effect (UI build) |
|---|---|
| Pages built on first use (`LazyPages`) | 3.9 s → 2.0 s (profiled, real display) |
| Labels selectable on first click | the per-label text control no longer built at start-up |
| Stylesheet and font warm-up while services start | ~0.5–0.9 s moved off the critical path |
| Keyring loaded on first use | 0.13 s of imports |

## Owner checks
| # | Check | Expected |
|---|---|---|
| M18-06 | Run `build\release\JARVIS-1.0.0-setup.exe` for real (or a copy you downloaded): SmartScreen → More info → Run anyway; tick "start with Windows" if you like | Installs without an admin prompt; Start menu has JARVIS |
| M18-07 | SC-01 on the installed app: Ctrl+Alt+J, ask "What's 15 % of ₹8,450?", Esc | Floating window, answer, hides on Esc |
| M18-08 | SC-02: "Open VS Code and Chrome" (allow once each) | Both open; Activity lists them |
| M18-09 | SC-18: tray → Turn off JARVIS | Exits within a few seconds; nothing left in Task Manager |
| M18-10 | First run in installed mode: onboarding asks for authorised folders; Models page guides Ollama | Onboarding shown once; data in `%LOCALAPPDATA%\JARVIS` |
| M18-11 | About JARVIS (tray) | Version 1.0.0, data folder, licences |
| M18-12 | Decide on start-up: 3.5 s vs 3 s | Accept, or evaluate Nuitka (new ADR) |
