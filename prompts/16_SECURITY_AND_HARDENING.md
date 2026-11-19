# Phase 16 — Security Hardening

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Systematically harden JARVIS before integration and release: complete prompt-injection defences and test corpus, emergency stop, threat-model review against the implemented system, argument fuzzing, audit-integrity UI, secrets and logging review, dependency/license audit with `THIRD_PARTY_LICENSES.md`, and fixes for every finding.

## 2. Documentation to read
`docs/12` (all), `11` §4.3, `04` SEC/PRV, `15` §4 security row, `KNOWN_ISSUES.md`, all ADRs, checklist SEC-012/015/016.

## 3. Preconditions
- [ ] Phases 1–15 *Completed* or deferrals recorded; full test suite passes now.

## 4. Dependencies
Dev-only: `hypothesis` (MPL-2.0) for fuzzing; `pip-licenses` (MIT) or a small custom script reading package metadata for license audit; `pip-audit` (Apache-2.0) for known-vulnerability check (network lookup of public advisory DB — inform owner). Ask before adding.

## 5. Files
```
src/jarvis/security/{emergency_stop,origin}.py (complete), injection_guard.py
tests/security/corpus/{web,docs,ocr}/*        (≥ 30 injection cases)
tests/security/test_injection_corpus.py, test_fuzz_tool_args.py, test_emergency_stop.py, test_no_secrets_in_logs.py
scripts/license_audit.py, scripts/security_review.md (checklist with results)
THIRD_PARTY_LICENSES.md
```

## 6. Depends on
All modules.

## 7. Interfaces
No new public contracts unless a fix requires it (then ADR + CONTRACT_VERSION bump).

## 8. Implementation requirements
1. Origin tracking complete: per-turn provenance graph (which tool results fed which proposed call); UNTRUSTED-derived L2+/risky calls forced to ask with source; tests.
2. Untrusted wrapping uniform across web, documents, OCR, transcripts, file reads; delimiter spoofing (content containing the delimiter) neutralised.
3. Emergency stop (`Ctrl+Alt+Shift+J`, tray): cancels all tasks, closes browser, stops voice, revokes session grants, pauses orchestrator; resume requires explicit click.
4. Fuzz tool argument models (hypothesis) — no crash, no path escape, no template injection.
5. Re-run STRIDE review (`docs/12` §7) against actual code; record each threat → mitigation → test evidence → residual risk.
6. Logs & DB scan for secrets/PII leakage with seeded fake secrets; DEBUG content logging off by default verified.
7. Elevation helper re-review (allowlist, HMAC, nonce, file ACLs) + test.
8. Check JARVIS opens no listening TCP ports (`psutil.net_connections` test).
9. License audit: all Python packages + external tools + models; flag non-commercial/GPL items; produce `THIRD_PARTY_LICENSES.md`.
10. Vulnerability check of locked dependencies (if owner approves network lookup); update vulnerable pins.
11. Fix all High/Medium findings; Low findings → `KNOWN_ISSUES.md`.

## 9. UI/UX
Emergency stop banner with Resume; Activity page "Verify integrity" result dialog; Permissions page shows policy checksum and last change.

## 10. Security
This phase. Zero unapproved actions in the corpus is a hard gate.

## 11. Error handling
Emergency stop must succeed even if core is busy (GUI triggers cancellation via thread-safe path; hard-kill child processes via Job Object if needed).

## 12. Async
Emergency stop completes ≤ 3 s; test under load.

## 13–14. Tests
All files listed in §5 plus re-run of the full suite; results with counts.

## 15. Acceptance criteria
FR-SEC-012, 015, 016 with evidence; NFR-SEC-001…007 and NFR-PRV-001…005 re-verified; security review document complete; no open High/Medium findings.

## 16. Documentation
`docs/12` updated to implemented reality, `docs/18`, `THIRD_PARTY_LICENSES.md`, status files, checklist, `NEXT_STEP.md` → Phase 17.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
