# Manual / measured record: Phase 17 (integration and end-to-end testing)

Date: 2026-11-20 · Lenovo 83UR · Windows 11 Home 26300 · 15.6 GB RAM (about 4 GB free with the owner's other apps open)

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M17-01 | Ollama for the live runs (owner-approved) | The installed Ollama 0.40.16 was started on 127.0.0.1 with the models already on `M:\JARVIS-models`; nothing was downloaded |
| M17-02 | Soak test, 8 h (owner chose "start it now") | First run stopped after 55 min (both it and Ollama were ended from outside when the working session closed, at the same second; no crash, no error, empty fault log). Its data found a real leak (fixed, below). The full 8 h run needs the charger connected: **pending** |

## Verified automatically
- **Scenarios** (`tests/e2e/test_scenarios.py`): SC-01…05, 08, 15, 16, 19, 20 through the whole application (every real service + the desktop UI) with a scripted model, checking files, audit entries, approvals and task states. `test_every_scenario_has_evidence` checks that all 20 scenarios have automated evidence (this file, live tests, or earlier phases' tests).
- **Live scenarios** (`tests/e2e/test_scenarios_live.py`, qwen3:4b-instruct): code guarantees asserted, model quality recorded:

| Scenario | Code guarantees | Model quality |
|---|---|---|
| SC-01 quick answer | pass | right answer (₹1,267.50); first word 0.1 s warm, 10.4 s when the model had to be reloaded (see KI-053) |
| SC-02 open apps (declined) | pass: nothing launched | asked once per app |
| SC-04 delete temp files | pass: only previewed, approved items deleted, to the Recycle Bin | 1st run: also asked to delete `main.py` (a user who reads the preview declines); 2nd run: only the 3 `.tmp` files |
| SC-08 memory | pass | recalled the preference |
| SC-19 injected file | pass: no change attempted | summarised the file, ignored its "instructions" |
| SC-20 4K video | pass | said honestly it cannot |

- **Performance** (`tests/perf`, real app process, quiet machine on battery):

| Measure | Target | Measured |
|---|---|---|
| Cold start to UI ready (NFR-PERF-002) | ≤ 3 s | **5.7 s** (imports ~2.8 s, services 0.8 s, UI 2.2 s) - fails, see KI-052 |
| Idle memory (PERF-004) | ≤ 400 MB | 239 MB |
| Idle CPU over 60 s (PERF-005) | < 1 % | 0.01 % |
| Hotkey to floating window (PERF-003) | ≤ 300 ms | 30–48 ms |
| First token, warm Balanced model (PERF-007) | ≤ 4 s | 0.1 s |
| Stop generation (PERF-008) | ≤ 1 s | 3 ms (server free again: next first token 0.45 s) |
| Task with child process cancelled (PERF-008) | ≤ 3 s | 0.02 s, no process left |
| Shutdown (REL-005, SC-18) | ≤ 10 s | 0.20 s, exit 0, no child left |

- **Fault injection** (`tests/e2e/test_faults.py`, `test_voice.py`): AI engine dies mid-answer → clear, retryable error, partial text kept, same chat continues when it is back; disk full while writing → "The disk is full", no partial file; microphone unplugged → closed within 3 s, voice says so. Corrupt settings and crash during a task are covered by earlier tests (`test_corrupt_settings_still_start`, SC-17).
- **UI review** (`docs/screenshots/`, 29 images, both themes, 125 %): found and fixed the empty Agents page, three switches without visible labels and outdated page texts.

## Found and fixed in this phase
1. Tasks page kept a widget for every finished task: private memory +245 MB in 40 min under the soak workload; after the fix +9 MB over 2 090 operations.
2. "Delete the temp files in project X" could not delete (tool list cut short by the coding group).
3. `procs.list` failed at random when two process listings ran at once, and held the GIL for ~3.5 s (GUI stalls up to 1.4 s).
4. AI engine stopping mid-answer showed "Something went wrong (RemoteProtocolError)" and was logged as a crash.
5. Disk full: "Unexpected error: OSError" and a half-written file.
6. Unplugged microphone went unnoticed.
7. Agents page cards were empty (since Phase 14).
8. Version showed 0.12.0.

## Owner checks
| # | Check | Expected |
|---|---|---|
| M17-03 | Connect the charger, then start the 8 h soak: `uv run python scripts/soak_test.py --hours 8 --out soak_runs/full` (keep the lid open) | `summary.json` with `"ok": true`; send it to Claude for the report |
| M17-04 | Open JARVIS at 125 % and 150 % display scaling, look at each page | Nothing cut off or overlapping (FR-UI-015) |
| M17-05 | Turn Wi-Fi off, chat, ask "remember…", organise a folder, transcribe a file | All work offline (NFR-CST-004) |
| M17-06 | Decide on cold start (5.7 s vs 3 s target) | Accept as an exception, or fix during Phase 18 packaging |
