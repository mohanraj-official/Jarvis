# Phase 17 — Full Integration and End-to-End Testing

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Prove that JARVIS works as one product on this laptop: run all scenarios SC-01…SC-20 (automated with scripted LLM **and** live-model smoke runs), measure every NFR with targets, run a multi-day soak test, fix integration defects, and produce a release-readiness report.

## 2. Documentation to read
`docs/02` §2 (scenarios), `04` (all NFRs), `15` (all), `IMPLEMENTATION_CHECKLIST.md`, `KNOWN_ISSUES.md`.

## 3. Preconditions
- [ ] Phases 1–16 *Completed* (or deferrals recorded); full suite passes now.
- [ ] Owner available for manual checks (hotkey, voice, UAC, DPI).

## 4. Dependencies
None new.

## 5. Files
```
tests/e2e/test_scenarios.py               (SC-01…SC-20; each scenario marks automated/live/manual)
tests/perf/{test_startup,test_idle,test_latency,test_cancel}.py
scripts/soak_test.py                       (scripted mixed workload for N hours with memory/handle leak tracking)
docs/REPORT_RELEASE_READINESS.md           (new: results tables with evidence)
tests/manual/phase17.md
```

## 6. Depends on
All modules.

## 7. Interfaces
E2E tests drive the app through `CoreBridge` and pytest-qt (no private access), plus `FakeProvider` scripts for deterministic behaviour.

## 8. Implementation requirements
1. Scenario harness: fresh temp data root, seeded workspace, fixture servers; each scenario asserts outcomes (files, DB rows, audit entries, approvals requested) not just "no exception".
2. Live smoke: same scenarios with the real Balanced model where meaningful; record pass/fail and qualitative notes (model-quality issues separated from code defects).
3. NFR measurement table with method, target, measured value, pass/fail (PERF-001…010, REL-001…006, SEC, PRV, MNT-003 coverage).
4. Soak: ≥ 8 h (owner-scheduled) mixed workload; track RSS, handles, threads, child processes, DB size; no growth trend beyond threshold; zero crashes.
5. Fix defects found; any unfixed → `KNOWN_ISSUES.md` with severity.
6. Update `IMPLEMENTATION_CHECKLIST.md` so every FR has final status with evidence link.

## 9. UI/UX
Full UI checklist (`docs/13` §9) across all pages, both themes, 125 % DPI; screenshot set saved under `docs/screenshots/`.

## 10. Security
Re-run security suite; SC-19 must pass live as well.

## 11–12. Error handling / Async
Fault injection: kill Ollama mid-stream, unplug mic, fill disk (simulated), corrupt settings, crash during task → expected recovery behaviours verified.

## 13–14. Tests
As above; report exact commands and counts.

## 15. Acceptance criteria
All P0 FRs *Implemented & tested*; all scenarios pass (or documented hardware/model limitations with owner sign-off); NFR targets met or exceptions approved; release-readiness report complete.

## 16. Documentation
Release-readiness report, `docs/06` final measurements, `docs/18` final, status files, `NEXT_STEP.md` → Phase 18.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
