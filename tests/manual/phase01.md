# Manual / environment record — Phase 1

Date: 2026-11-18 · Machine: Lenovo 83UR (Core Ultra 5 322, 16 GB) · Windows 11 Home 26300

| # | Check | Steps | Expected | Actual | Result |
|---|---|---|---|---|---|
| M1-01 | uv installed | `winget install --id astral-sh.uv -e --source winget` (owner approved) | uv on PATH | uv 0.13.9 | Pass |
| M1-02 | Project Python | `UV_PYTHON_INSTALL_DIR=M:\Dexter AI\JARVIS\.uv\python`, `uv python install 3.13` | 3.13 outside Claude's virtualised AppData | CPython 3.13.18 at `.uv\python`, SQLite 3.53.1 | Pass |
| M1-03 | Environment sync | `uv sync` | venv + lockfile | 20 packages, `.venv` based on `.uv\python\cpython-3.13-windows-x86_64-none` | Pass |
| M1-04 | Self-test timing | `uv run python -m jarvis --headless --selftest` | exit 0 in < 10 s | exit 0, 2.4 s; demo task succeeded; subprocess cancel 0.018 s, child killed; Job Object active; git 2.56.1 detected; ollama/ffmpeg "not found" (correct) | Pass |
| M1-05 | Full quality check | `powershell -ExecutionPolicy Bypass -File scripts\check.ps1` | all PASS | ruff check PASS, ruff format PASS, pytest 319 passed in 27 s | Pass |

## Observations
- The Claude desktop app virtualises writes under `%APPDATA%` (MSIX package redirection). A Python installed there by a Claude session would be invisible to the owner's own terminals, so the project interpreter lives in `.uv\python` (ADR-019).
- First full test run hung: the headless primary process printed its "running" line without flushing, so the test's `readline()` blocked. Fixed (`flush=True`) and the test now has a 30 s watchdog and kills the whole process tree.
