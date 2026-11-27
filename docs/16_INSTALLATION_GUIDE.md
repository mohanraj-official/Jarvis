# 16 — Installation Guide

Status: **§2 verified on the target laptop on 2026-11-18 (Phase 1).** Later sections are executed in the phase noted, with owner approval for every install.

## 1. Requirements
- Windows 11 x64, 16 GB RAM recommended (8 GB minimum with the Fast profile), ~10 GB free disk for app + one LLM + voice models.
- Internet only for initial downloads.

## 2. Development setup (Phase 1)

```powershell
# 1. Install uv (Python & dependency manager) — free, MIT/Apache-2.0
winget install --id astral-sh.uv -e
```
```powershell
# 2. Open a new terminal, go to the project
cd "M:\Dexter AI\JARVIS"
```
```powershell
# 3. Install Python 3.13 for this project only (does not affect the system Python 3.15).
#    It is stored inside the project (.uv\python, gitignored) — see ADR-019.
$env:UV_PYTHON_INSTALL_DIR = "M:\Dexter AI\JARVIS\.uv\python"
uv python install 3.13
```
```powershell
# 4. Create the venv and install locked dependencies (core + dev groups)
uv sync
```
```powershell
# 5. Verify
uv run python -c "import sys; print(sys.version)"
uv run pytest -q
```
```powershell
# 6. Foundation self-test (Phase 1) — prints a JSON summary, exit code 0 = healthy
uv run python -m jarvis --headless --selftest
```
```powershell
# 7. Full quality check (lint + format + tests with coverage)
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
```
```powershell
# 8. Read-only environment audit -> data\environment.json
uv run python scripts/audit_environment.py
```
```powershell
# 9. Start the desktop app (Phase 2+). Add --minimized to start in the tray.
uv run python -m jarvis
```
```powershell
# 10. Measure startup, idle cost, hotkey latency and shutdown on this machine
uv run python scripts/measure_ui.py
```

Verified versions (2026-11-18): uv 0.13.9 · CPython 3.13.18 · pydantic 2.14.3 · aiosqlite 0.22.1 · psutil 7.2.2 · pywin32 312 · tomli-w 1.2.0 · pytest 9.2.0 · pytest-asyncio 1.5.0 · pytest-cov 7.1.0 · ruff 0.17.5. Exact pins: `uv.lock`.

**Fallback without uv:** install Python 3.13 from python.org or `winget install Python.Python.3.13`, then `py -3.13 -m venv .venv` and `.venv\Scripts\pip install -e .[dev]` (no lockfile guarantees).

## 3. Optional feature groups
None: all features are in the main dependency list (`pyproject.toml`). The dev group adds the test tools and, since Phase 18, the build tools (`pyinstaller`, `pyinstaller-hooks-contrib`).

## 4. External components

| Component | Phase | Install | Notes |
|---|---|---|---|
| Ollama | 3 | `winget install --id Ollama.Ollama -e` (verified 0.40.16, ~3.2 GB) | The installer starts the Ollama tray app and adds it to Startup. JARVIS uses that server as **external** and never stops it. **Model folder:** the tray app's own *Settings → Model location* wins over the `OLLAMA_MODELS` environment variable; on this laptop it is set to `M:\JARVIS-models`. If no server is running, JARVIS starts a private one (`models.models_dir`, cloud features off). |
| First models | 3 | Models page → Download (shows size/RAM/license first), or `uv run python scripts/model_tool.py pull qwen3:4b qwen3:1.7b` | qwen3:4b 2.50 GB + qwen3:1.7b 1.36 GB |
| Playwright driver | 7 | Installed with the Python package; uses preinstalled **Microsoft Edge** (`channel="msedge"`) — no browser download | |
| FFmpeg | 13 | `winget install --id Gyan.FFmpeg.Essentials -e` (verified 9.0.2 essentials build, GPL-3.0, ~115 MB) | JARVIS finds it on PATH, in WinGet's Links folder, or in WinGet's package folder (`%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg-*\bin`; winget did not create a command alias here). Or set the path in Settings. Without FFmpeg, the audio/video tools say how to install it |
| Piper + voice | 9 | Downloaded by JARVIS Voice page (shows size/license) | Stored in `<models>\piper` |
| faster-whisper model | 9 | Downloaded on first use (Voice page) | Stored in `<models>\whisper` |
| Git | — | Already installed | |
| GitHub token | 11 (optional) | User creates a fine-grained PAT; JARVIS stores it in Windows Credential Manager | Never required |

## 5. First run
1. JARVIS creates `data/`, `logs/`, `models/` (dev) or `%LOCALAPPDATA%\JARVIS` (installed).
2. Onboarding: choose authorised folders, hotkey, start-with-Windows, theme.
3. Model Manager shows Ollama status and recommends the Balanced model for this hardware.

## 6. Installed build (v1.0, Phase 18)
**Install**
1. Download `JARVIS-<version>-setup.exe` and `SHA256SUMS.txt`.
2. Check the file is the one that was built: `Get-FileHash .\JARVIS-<version>-setup.exe -Algorithm SHA256` must show the hash in `SHA256SUMS.txt` / `RELEASE_NOTES.md`.
3. Run it. It is not code-signed (a certificate costs money), so Windows SmartScreen may say *Windows protected your PC*: choose *More info* → *Run anyway* (only after step 2).
4. No administrator rights are needed. Options: desktop shortcut, start with Windows (both off by default).

**Where things go**
| What | Where |
|---|---|
| Program (read-only to JARVIS) | `%LOCALAPPDATA%\Programs\JARVIS` (`jarvis.exe`, three helpers, `_internal\`) |
| Your data: chats, memories, settings, logs, models | `%LOCALAPPDATA%\JARVIS` |
| Start with Windows | `HKCU\…\Run\JARVIS` (the same switch as Settings → General) |

**After installing:** Ollama, models, FFmpeg and voice files are not bundled. JARVIS's Models, Voice and Settings pages show how to get each (size and licence first), as in §4.

**Upgrade:** run the newer installer; it replaces the program and keeps your data. The database is backed up before any migration.

**Uninstall:** Settings → Apps → JARVIS → Uninstall. You are asked whether to delete your data (default: keep it).

**Build it yourself:** `powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1` (needs Inno Setup 6: `winget install --id JRSoftware.InnoSetup -e --scope user`). Output: `build\release\`.

## 7. Troubleshooting
| Symptom | Check |
|---|---|
| Hotkey does nothing | Another app owns the combo → Settings → Hotkeys shows conflict |
| "Ollama not running" | Models page → Start runtime; or run `ollama serve` |
| Very slow answers | Switch to Fast profile; close memory-heavy apps; check System Monitor |
| No microphone | Windows Settings → Privacy & security → Microphone → allow desktop apps |
| SmartScreen blocks the installer | Check the SHA-256 (§6), then More info → Run anyway |
| "An Application Control policy has blocked this file" (installer, `jarvis.exe`, or `uv run python`) | Windows **Smart App Control** is on and blocks unsigned programs (KI-060). There is no "Run anyway". JARVIS runs only with it off: Windows Security → App & browser control → Smart App Control settings → Off. Read Windows' warning first: on many Windows 11 versions it cannot be turned back on without resetting Windows |
| Antivirus quarantines `jarvis.exe` | PyInstaller programs are sometimes flagged by mistake; check the SHA-256, then restore it and add an exclusion for `%LOCALAPPDATA%\Programs\JARVIS` |
| Missing `VCRUNTIME140.dll` | The build includes the runtime it needs; if Windows still reports it, install the Microsoft Visual C++ Redistributable (x64) |
