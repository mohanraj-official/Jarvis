# Phase 18 — Desktop Packaging and Release

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Ship JARVIS v1.0 as a reliable Windows application: PyInstaller one-folder builds of `jarvis.exe`, `jarvis-elevated.exe` and the STT worker, a per-user Inno Setup installer (no admin), correct data locations, Start-menu shortcut, optional start-with-Windows, bundled licenses, about dialog, smoke test on the built artifact, and release notes.

## 2. Documentation to read
`docs/16`, `08` §7, `03` PKG, `18`, `THIRD_PARTY_LICENSES.md`, `docs/REPORT_RELEASE_READINESS.md`.

## 3. Preconditions
- [ ] Phase 17 *Completed* with release-readiness sign-off from the owner.
- [ ] Inno Setup installed by owner (`winget install --id JRSoftware.InnoSetup -e`) — free.

## 4. Dependencies
Dev-only: `pyinstaller` (GPL with bootloader exception). Inno Setup (external, free).

## 5. Files
```
packaging/jarvis.spec, packaging/jarvis_elevated.spec, packaging/stt_worker.spec
packaging/installer.iss
packaging/version_info.txt
scripts/build_release.ps1                  (clean → uv sync --frozen → tests → pyinstaller → inno → smoke test → checksums)
scripts/smoke_test_build.py                (launch built exe in --selftest mode; verify data paths, DB migration, capability probe)
src/jarvis/ui/about_dialog.py
RELEASE_NOTES.md
```

## 6. Depends on
All modules; `core.paths` installed-mode resolution (`%LOCALAPPDATA%\JARVIS`).

## 7. Interfaces
CLI flags unchanged (`--headless --selftest`); installed builds detect frozen mode (`sys.frozen`).

## 8. Implementation requirements
1. One-folder builds (faster start than one-file, AV-friendlier); include Qt plugins needed only (platforms, imageformats, styles); exclude test/dev packages; include `config/`, `assets/`, migrations.
2. Separate executables share a common runtime folder where possible to save disk.
3. Installer: per-user `%LOCALAPPDATA%\Programs\JARVIS`, Start-menu shortcut, optional desktop shortcut & start-with-Windows, uninstaller with "Remove my data" checkbox (default unchecked); no admin; no bundled models (downloaded via Model Manager).
4. External tools (Ollama, FFmpeg, Piper) are not bundled except where license and size allow and the owner approves (Piper GPL → if bundled, include its license and source offer).
5. Version stamping: `__version__`, exe version info, about dialog with licenses viewer.
6. Code signing: none (₹0) — document SmartScreen warning and how to verify SHA-256 checksums.
7. Smoke test on built output and on installed app (fresh Windows user profile if possible).
8. Startup time of packaged build measured (NFR-PERF-002); if poor, evaluate Nuitka (new ADR, owner approval).

## 9. UI/UX
About dialog; first-run onboarding verified in installed mode.

## 10. Security
Installed files read-only to the app at runtime; data only in `%LOCALAPPDATA%\JARVIS`; elevated helper path validated before `runas` (no DLL search-order hijack: absolute paths, `SetDllDirectory("")` in helper).

## 11. Error handling
Missing VC++ runtime (bundle with PyInstaller or document); antivirus false positives (document); upgrade over existing install keeps data and runs migrations with backup.

## 12. Async
No change; verify UI responsiveness in packaged build.

## 13–14. Tests
Build script runs the full test suite first; smoke tests on artifact and installed app; upgrade test from previous build.

## 15. Acceptance criteria
FR-PKG-001…005 with evidence; installer installs/uninstalls cleanly without admin; packaged app passes smoke test and SC-01, SC-02, SC-18 manually; checksums published in release notes.

## 16. Documentation
`docs/16` final install guide, `README.md` (download/install section), `RELEASE_NOTES.md`, `CHANGELOG.md` v1.0, status files (project complete), `NEXT_STEP.md` → maintenance backlog item.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
