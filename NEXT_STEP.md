# Next Step

## Phase 18: Desktop packaging and release (v1.0)
Prompt: [prompts/18_PACKAGING_AND_RELEASE.md](prompts/18_PACKAGING_AND_RELEASE.md)

### Goal
Ship JARVIS v1.0 as a Windows application:
- PyInstaller one-folder builds of `jarvis.exe`, `jarvis-elevated.exe` and the speech worker;
- a per-user Inno Setup installer (no admin), Start-menu shortcut, optional start with Windows;
- data in `%LOCALAPPDATA%\JARVIS`, bundled licences, an About dialog;
- a smoke test on the built program, checksums and release notes.

### Prerequisites
- [x] Phase 17 completed: all 20 scenarios have passing automated evidence; release-readiness report in `docs/REPORT_RELEASE_READINESS.md`.
- [ ] **Owner sign-off** on the readiness report, including the cold-start decision (M17-06: accept 5.7 s, or make start-up faster as part of packaging).
- [ ] Optional before release: the 8 h soak with the charger connected (M17-03).
- [ ] Inno Setup installed by the owner (`winget install --id JRSoftware.InnoSetup -e`, free); `pyinstaller` as a dev-only package (asked first, with size and licence).

### How to start
Say **START NEXT MODULE**.
