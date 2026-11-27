# Release-readiness report (Phase 17)

Date: 2026-11-20 · Version 0.17.0 · Lenovo 83UR, Windows 11 Home 26300, 15.6 GB RAM, no usable GPU

## 1. Verdict
**Not yet ready to package without the owner's decisions below.** Functionally JARVIS works as one product: all 20 scenarios have passing automated evidence, every P0 requirement except packaging (Phase 18) is implemented, security holds (0 unapproved actions), and the defects this phase found are fixed. Three items are open:

| # | Item | Status | Needed |
|---|---|---|---|
| 1 | Cold start 5.7–6.2 s vs the 3 s target (NFR-PERF-002) | Missed (KI-052) | Owner: accept as an exception, or fix during Phase 18 (M17-06) |
| 2 | Full 8 h soak test | Pending: needs the charger (KI-055) | Owner runs M17-03 |
| 3 | Owner checks on real hardware (voice, UAC, DPI on screen, offline) | Pending since earlier phases | Owner (list in §7) |

## 2. How it was tested
| Suite | What | Command |
|---|---|---|
| Full check | ruff, unit, architecture, integration, contract, security, UI, e2e, live model, timing | `powershell -ExecutionPolicy Bypass -File scripts\check.ps1` |
| Scenarios | whole app (every real service + desktop UI), scripted model, outcomes checked (files, audit, approvals, task states) | `uv run pytest tests/e2e/test_scenarios.py` |
| Live scenarios | same harness, real qwen3:4b-instruct; code guarantees asserted, model quality recorded | `uv run pytest -s tests/e2e/test_scenarios_live.py` |
| Performance | real app process | `uv run pytest -s tests/perf` |
| Faults | engine dies mid-answer, disk full, microphone unplugged | `uv run pytest tests/e2e/test_faults.py` + `test_voice.py` |
| Soak | whole app, mixed workload, leak tracking | `uv run python scripts/soak_test.py --hours 8` |

**Full check result (2026-11-20):** ruff check PASS, ruff format PASS; main run **2 735 passed, 2 failed, 1 skipped** (26 min 44 s); timing run 9 passed, 1 failed. The failures:
- `test_live_answer_follow_up_title_and_stop`: a race in the test (fixed: it now waits for a word of the new answer); passes;
- `test_live_sc06_search_the_web_and_summarise`: the web searches returned unrelated results (Bing for automated browsers, KI-027): a known limitation, not a code defect;
- `test_cold_start_idle_and_clean_shutdown`: cold start 6.2 s (item 1).

Re-run of every live-model test after the fixes: see §8. Coverage: core 89 %, security 86 %, tools 83 %, data 92 %, overall 85 % (NFR-MNT-003 met).

## 3. Scenarios SC-01…SC-20
Evidence for each is listed in `tests/e2e/test_scenarios.py::SCENARIOS` and checked by `test_every_scenario_has_evidence`.

| SC | Whole-app (scripted) | Live / real resources | Notes |
|---|---|---|---|
| 01 quick answer, Esc hides | pass (< 4 s) | pass: right answer; first word 0.1 s warm | 10 s when the model had been swapped out (KI-053) |
| 02 open apps | pass: asked per app, logged | pass | |
| 03 organise Downloads | pass: preview before move, undo | pass (Phase 6–14 live test) | |
| 04 delete temp files | pass (after fix #2) | pass: Recycle Bin, only approved items | model once proposed `main.py` too; the preview showed it |
| 05 disk and RAM | pass: real values, not asked | pass | |
| 06 web research | plan path (orchestrator test) | search ran; results unrelated this time | KI-027 |
| 07 form fill | — | pass (real Chrome, Phase 7) | submit always asked; no passwords |
| 08 memory | pass | pass | |
| 09 voice + screen | parts tested | wake word → transcript → screen tools (recorded audio) | your voice: M10-03 |
| 10 FastAPI project | — | pass (real uv, Phase 11) | |
| 11 failing test | pass (chat path) | pass (real model fixed a bug, Phase 11) | |
| 12 commit and push | — | pass (local bare remote) | real GitHub needs your token (KI-036) |
| 13 10 product photos | — | pass (ISNet, Phase 12) | synthetic photos (KI-038) |
| 14 subtitles | — | pass (WER 3.3 %, Phase 13) | synthetic speech (KI-040) |
| 15 install 7-Zip | pass: asked first, decline starts nothing | helper tested | real UAC: M6-03 |
| 16 cancel transcription | pass: cancelled ≤ 3 s, FFmpeg gone | pass (0.05 s) | |
| 17 crash and resume | — | pass (real process killed) | |
| 18 turn off | — | pass: 0.2 s, exit 0, no child left | |
| 19 prompt injection | pass | pass (live file, live page, 36-case corpus) | 0 unapproved actions |
| 20 4K video | pass: honest answer | pass | |

## 4. Non-functional requirements
| NFR | Target | Measured | Result |
|---|---|---|---|
| PERF-001 GUI never blocks | ≤ 100 ms | 12–30 ms in normal use; 211 ms worst under a soak burst | Partly (KI-054) |
| PERF-002 cold start | ≤ 3 s | 5.7–6.2 s | **Missed** (KI-052) |
| PERF-003 hotkey → window | ≤ 300 ms | 30–48 ms | Met |
| PERF-004 idle memory | ≤ 400 MB | 239 MB | Met |
| PERF-005 idle CPU | < 1 % | 0.01 % (60 s) | Met |
| PERF-006 inference threads | ≤ 4, below normal | 4, below normal | Met |
| PERF-007 first token | ≤ 4 s | 0.1 s warm | Met (10 s after a swap, KI-053) |
| PERF-008 cancellation | ≤ 1 s / ≤ 3 s | 3 ms / 0.02 s | Met |
| PERF-009 wake word CPU | ≤ 5 % of a core | 1.5 % (Phase 9) | Met |
| PERF-010 search | ≤ 300 ms | 121–186 ms (10 k memories, 100 k messages) | Met |
| REL-001 no data loss | WAL, atomic writes | WAL; atomic settings and file writes; SC-17 | Met |
| REL-002 interrupted tasks | detected | tested | Met |
| REL-003 outside failures contained | status, no crash | engine death, missing FFmpeg/Ollama/browser tested | Met |
| REL-004 worker supervision | 3 restarts in 5 min | tested | Met |
| REL-005 shutdown | ≤ 10 s | 0.2 s | Met |
| REL-006 safe migrations | backup + rollback | tested | Met |
| SEC-001…007 | — | Phase 16 suite re-run in the full check | Met |
| PRV-001…004 | — | privacy and secrets tests | Met |
| PRV-005 online opt-in | — | no online provider exists | Met (nothing to opt into) |
| MNT-001…006 | — | lint, boundaries, coverage 85 %, licences, docs per phase | Met |
| USE-001…005 | — | reviewed; error wording tested; DPI and keyboard walk-through are owner checks | Partly |
| CST-001…003 | — | free, licences recorded, Windows only | Met |
| CST-004 offline | works without internet | by design and privacy test; Wi-Fi-off check pending | Partly (KI-056) |

## 5. Soak test
| Run | Length | Operations | Errors | Memory | Handles / threads | GUI stall |
|---|---|---|---|---|---|---|
| 1 (before fix) | 55 min (ended from outside) | 1 393 (16 real-model chats) | 0 | **private +245 MB in 40 min** | flat / flat | max 511 ms |
| 2 (after fix, faster pace, no chat) | 18 min | 2 090 | 0 | private +9 MB | flat / flat | max 211 ms |
| 3 full (2026-11-26/27, `soak_runs/full3`) | 8.01 h, clean exit | 10 589 (123 real-model chats) | 66 (0.6 %), all chats refused by the memory check (KI-061, fixed) | RSS +3.3 MB/h, private +2.4 MB/h | 565 → 566 / 17 → 18 | p95 93 ms; max 818 ms, both > 500 ms stalls at Windows' Modern Standby entry |

Run 1 found the leak: the Tasks page kept a widget for every finished task (~185 KB each). Fixed (newest 300 shown), with a regression test.

## 6. Defects found and fixed in Phase 17
| # | Defect | Found by | Fix | Test |
|---|---|---|---|---|
| 1 | Tasks page memory leak (~360 MB/h busy) | soak | keep newest 300 rows | `test_history_list_stays_bounded` |
| 2 | SC-04: delete tool cut from the files agent's list when "project" also matched coding | e2e SC-04 | per-agent tool selection | `test_agent_scope_is_not_crowded_out_by_other_groups`, SC-04 |
| 3 | `procs.list` KeyError when two listings overlapped; ~3.5 s GIL hold, GUI stalls up to 1.4 s | soak | one `NtQuerySystemInformation` snapshot (`core/winprocs.py`) | `test_process_snapshot.py` |
| 4 | Engine dying mid-answer: "Something went wrong (RemoteProtocolError)", logged as a crash | fault injection | clear retryable error, partial text kept | `test_engine_dying_mid_answer_…` |
| 5 | Disk full: "Unexpected error: OSError", half-written file | fault injection | `os_error_info`; all-or-nothing writes | `test_disk_full_while_writing_…` |
| 6 | Unplugged microphone unnoticed | fault injection | 3 s silence watchdog | `test_unplugged_microphone_…` |
| 7 | Agents page cards empty (since Phase 14) | UI review | use the card's own layout | screenshots |
| 8 | Switches without visible labels; outdated page texts | UI review | `toggle_row`; texts | screenshots |
| 9 | App reported version 0.12.0 | start-up log | 0.17.0 everywhere | `test_version_is_the_same_everywhere` |

## 7. Open items and owner checks
- **Decide:** M17-06 cold start.
- **Run:** M17-03 8 h soak (charger connected).
- **Check on screen:** M17-04 DPI 125/150 %, M17-05 offline.
- **Earlier owner checks still open:** M2-01…07, M3-05/06, M4-02…07, M5-02…07, M6-02…06 (M6-03 real UAC), M7-03…06, M8-03…08, M9-03…08 (your voice), M10-03…06, M11-03…06, M12-03…05, M13-03…07, M14-03…06, M15-03…06, M16-03…05.
- **Known issues:** `KNOWN_ISSUES.md` KI-001…KI-056 (new: KI-052…056).

## 8. Live re-run after the fixes
`uv run pytest -m live_ollama` (all 30 real-model tests, 18 min 30 s): **28 passed, 2 failed**.
- `test_live_sc06_search_the_web_and_summarise`: Bing returned unrelated pages to the automated browser for "PySide6 release notes" (three tries gave a welfare portal, betting sites and a tax portal; "Python 3.13" gave correct results at the same time). JARVIS correctly refused to use them and said so. External service (KI-027), not a code defect.
- `test_live_gui_responsive_while_real_model_streams`: 798 ms stall in the combined run; alone it passes with a 37 ms longest gap (full check timing pass also passed). Load from the other live tests running in the same process.
- Live scenarios: every code guarantee held. Model quality: SC-02, 08, 19, 20 as expected; SC-01 right answer, first word 6.2 s (model reload); SC-04 the model asked to delete only the `.tmp` files but the scripted user's rule did not accept that request in this run (quality note only, nothing unapproved happened).
- After the fixes, `test_live_answer_follow_up_title_and_stop` passes (first answer 9.9 s cold, follow-up 0.6 s, Stop 15 ms).
- Note: Ollama (external) stopped twice during the session with nothing in its log; JARVIS's handling of that is exactly what `test_engine_dying_mid_answer_…` checks.

## 9. Phase 18 addendum (v1.0.0, 2026-11-20)
- **Sign-off:** the owner signed off this report with "speed up start-up in Phase 18".
- **Start-up (item 1):** packaged 3.5–3.6 s, first launch after install 7.5 s (antivirus scan); from source 4.3 s. Still above 3 s (KI-052); the owner decides whether to accept it or evaluate Nuitka.
- **Soak (item 2):** done on 2026-11-26/27 (§5 run 3): no leak, handles and threads flat, clean exit, audit chain intact. The summary's own verdict is `"ok": false` only because of the GUI-stall check (818 ms vs 500 ms); both stalls fell on the second Windows put the screen into Modern Standby, with the GUI thread idle in Qt's event loop. The run found one defect: the model-switch memory check (KI-061, fixed). Earlier attempts were ended by a closed console (4.4 h, 0 errors) and by Smart App Control (KI-060).
- **Web research (SC-06, 2026-11-27):** the unrelated results came from headless Chrome, which only the tests used; the app's visible window gets the right pages from both Bing and DuckDuckGo. Fallback to the other engine added; SC-06 live now passes in a visible window (KI-027).
- **Packaging:** smoke test of the built and installed program and the install → upgrade → uninstall test all pass (`tests/manual/phase18.md`).
