# 15 — Testing Strategy

## 1. Principles
- Tests are written with each module, not afterwards. A module is not complete until its tests run and pass (Gate 7).
- **Never fake results.** Report the exact command and real output. Skipped tests are listed with the reason.
- Tests needing real external components (Ollama, Edge, microphone, FFmpeg, UAC) are marked and run when the component exists; their absence is reported, not hidden.

## 2. Test layout and markers

```
tests/
  unit/<package>/test_*.py          fast, no I/O beyond tmp_path, no network
  integration/test_*.py             real SQLite, real subprocesses (python -c), real Qt widgets
  contract/test_tools.py            every registered tool spec
  contract/test_provider.py         LLM provider contract (fake + live)
  architecture/test_imports.py      layer rules (NFR-MNT-002)
  security/test_*.py                path guard, policy table, injection corpus, redaction, audit chain
  ui/test_*.py                      pytest-qt
  e2e/test_scenarios.py             SC-xx scenarios (Phase 17)
  fixtures/                         sample files, injection pages, audio clips (short, synthetic)
```

pytest markers (registered in `pyproject.toml`, `--strict-markers`):

| Marker | Meaning | Default run? |
|---|---|---|
| `unit` | pure logic | yes |
| `integration` | local resources only | yes |
| `ui` | needs Qt (offscreen OK) | yes |
| `live_ollama` | needs Ollama running + a model | auto-skip with reason if unavailable |
| `live_browser` | needs Edge via Playwright | auto-skip with reason |
| `live_audio` | needs microphone/speakers | opt-in `-m live_audio` |
| `live_ffmpeg` | needs FFmpeg | auto-skip with reason |
| `manual` | scripted manual check with recorded result | never automatic |
| `slow` | > 10 s | yes in full run |

## 3. Commands
```powershell
uv run ruff check .
uv run ruff format --check .
uv run pytest -q                                  # default suite
uv run pytest -q -m "live_ollama or live_browser or live_ffmpeg"
uv run pytest --cov=jarvis --cov-report=term-missing
```
Phase 1 adds `scripts/check.ps1` that runs lint + tests and prints a summary used in completion reports.

## 4. Levels

| Level | Focus | Examples |
|---|---|---|
| Unit | Logic, state machines, validation | task transitions, settings validation, policy decisions, path canonicalisation, token budgeting, diff validation, SRT formatting |
| Integration | Real components together | DB migrations + repos; TaskManager with real subprocess cancel; Ollama provider streaming; Playwright on a local test page served by `http.server` on 127.0.0.1; FFmpeg on generated test media (`lavfi` sources — no downloads) |
| Contract | Interfaces | tool specs, provider suite, agent specs |
| UI | Widgets and responsiveness | page renders, buttons wired, theme switch, approval dialog decisions, **UI-stall test** (core task sleeps/blocks 10 s while timer drift < 100 ms) |
| Security | Abuse cases | `..\` traversal, junctions, ADS, UNC, device paths; command template injection (`; & | $()`); arg fuzzing (hypothesis, optional); prompt-injection corpus (zero unapproved actions); audit tamper detection; secret redaction; elevated-helper rejects unsigned/stale/unknown requests |
| End-to-end | User scenarios SC-01…SC-20 | driven through `CoreBridge` with a scripted LLM (`FakeProvider` returning fixed decisions) **and** a live-model smoke run |
| Performance | NFR targets | startup time, idle RAM/CPU, first-token latency, FTS latency, cancellation latency |

## 5. Test doubles
- `FakeProvider` (deterministic LLM scripted per test) — used to test orchestration logic independently of model quality.
- `FakeApprovalService` (auto-approve/deny/timeout).
- `FakeProcessSupervisor`, `FakeClock`, temporary data roots (`tmp_path`) — tests never touch the real `data/`.
- Live-model evaluation is separate from correctness tests: `scripts/eval_routing.py` measures routing/tool-choice accuracy of the chosen model on a fixed prompt set and records the score (Phase 3, 14).

## 6. Quality gates per module (from the master prompt)

| Gate | Evidence required in completion report |
|---|---|
| 1 Architecture | Matches 08/09/11; architecture test passes |
| 2 Code quality | ruff clean; public APIs typed |
| 3 Functionality | Acceptance criteria demonstrated (test or recorded manual check) |
| 4 Error handling | Tests for each documented failure mode |
| 5 Security | Relevant security tests pass; permissions enforced |
| 6 Responsiveness | UI-stall test for any UI-touching feature |
| 7 Testing | Exact commands and pass/fail/skip counts |
| 8 Integration | Tests against previously completed modules |
| 9 Documentation | Updated docs listed |
| 10 Acceptance | Each FR ID marked in checklist with evidence |

## 7. Coverage targets
≥ 80 % lines for `core`, `data`, `security`, `tools`, `tasks`; ≥ 60 % overall (NFR-MNT-003). Coverage is a floor, not a goal; no assertion-free tests.

## 8. Manual test records
Hardware-dependent checks (hotkey in other apps, tray, UAC, microphone, DPI) are recorded in `tests/manual/<phase>.md` with date, steps, expected, actual, pass/fail.
