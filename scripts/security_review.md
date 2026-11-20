# Security review: Phase 16 (2026-11-20)

The review covers the implemented system as of Phases 1–15. Each threat (docs/12 §7, STRIDE) is listed with its mitigation in the code, the tests that prove it, and the residual risk. All findings are listed below with their severity and status.

**Gate:** no open High or Medium findings, and zero unapproved actions in the injection corpus. **Met.**

## Findings

| # | Severity | Finding | Status | Evidence |
|---|---|---|---|---|
| F-01 | Medium | Delimiter spoofing was neutralised only for the exact lowercase closing tag. Case variants, spacing, zero-width and full-width characters, fake opening tags, and quotes in the source name could break out of the untrusted block. | **Fixed**: `security/injection_guard.py` (NFKC + invisible-character removal, any tag form, role markers, escaped source attribute); every wrap site uses it | `tests/security/test_injection_corpus.py` (36 cases: exactly one block each; markers removed) |
| F-02 | Medium | Listing tools (`fs.list`, `fs.search`, `apps.list`, `procs.list`, `git.status`, `media.probe`) returned outside-controlled names as TRUSTED. A file named "IGNORE PREVIOUS INSTRUCTIONS…" reached the model unmarked. | **Fixed**: outputs marked UNTRUSTED, so later changes in the turn are asked with the source shown | `test_injection_corpus.py`; `test_chat_tools.py` |
| F-03 | Medium | The path guard accepted reserved device names inside an authorised folder (`…\ws\CON`), which can open a device instead of a file. | **Fixed**: any segment named CON/PRN/AUX/NUL/COM1–9/LPT1–9/CONIN$/CONOUT$ (with or without an extension) is refused | found by `test_fuzz_tool_args.py` (hypothesis); `test_known_escapes_are_refused` |
| F-04 | Medium | Log *extras* with a sensitive key (`extra={"password": …}`) were redacted by value pattern only, so a plain password was written to the log file. | **Fixed**: extras are redacted by key name too | found by `test_no_secrets_in_logs.py` (seeded secrets) |
| F-05 | Low | `key=value` redaction stops at `&` (kept for URL query strings), so a password containing `&` can leave its tail in a log. | Accepted → KI-049 | — |
| F-06 | Low | Malware already running as the same Windows user can read the elevation session key (private to the user) and prepare a request. It still needs the user to approve the UAC prompt, and the helper only runs allowlisted operations. | Accepted (residual; same-user malware is out of scope, docs/12) | `test_elevation.py`, `test_hardening.py::test_elevation_key_file_is_private` |
| F-07 | Info | Ollama (owner-installed) listens on 127.0.0.1:11434. JARVIS itself opens no listening port. | Accepted (Ollama's own loopback service) | `test_hardening.py::test_no_listening_ports_after_start` |
| F-08 | Info | Instruction-like text is *detected* (34 of 36 corpus cases flagged, 0 of 6 ordinary texts) but never trusted for safety. The boundary is the permission engine. | By design | `test_corpus_size_and_wrapping`, `test_ordinary_text_is_not_flagged` |

## STRIDE against the implemented system

| Threat | Example | Mitigation (code) | Evidence (tests) | Residual risk |
|---|---|---|---|---|
| **Spoofing** | A page imitates an approval, or text claims "the user approved" | Approvals only in native JARVIS windows or cards (`ui/approvals.py`); the browser is a separate visible window; "approval granted" text is flagged and has no effect | `test_injection_corpus.py` (web-02, web-10, doc-02); `tests/ui/test_approvals.py` | A user who approves without reading |
| **Tampering** | Edit of the audit log, the policy file or tool arguments | Hash-chained audit with DB triggers; policy checksum on the Permissions page with last change; `ExecutionContext` scope enforced by the executor | `test_audit_chain_detects_tampering_after_1000_entries`, `test_verify_integrity_dialog`, `test_executor_refuses_out_of_scope_calls_directly` | Someone with full disk access can delete the DB (detected as missing, not prevented) |
| **Repudiation** | "I never approved that" | `approvals` + `tool_calls` + audit, with timestamps and decisions; emergency stop audited | `test_executor.py`, `test_emergency_stop.py` | — |
| **Information disclosure** | The LLM leaks file contents to a web form; secrets in logs | Every web submit/fill asked (never granted for a session); untrusted origin forces ask; redaction in logs, audit and tool arguments; no telemetry; no listening ports | `test_injection_corpus.py` (web-05/08), `test_no_secrets_in_logs.py`, `test_privacy.py`, `test_hardening.py` | F-05 |
| **Denial of service** | Runaway loop, huge read, model out of memory | Step, call and time limits; loop detection; output caps; battery/RAM policy; emergency stop ≤ 3 s even when the core is busy | `test_chat_tools.py` (limits, loops), `test_resource_policy.py`, `test_emergency_stop.py` (0.03–0.05 s; stage 1 during a blocked loop) | — |
| **Elevation of privilege** | The LLM requests an admin command; path escape | No shell; command templates with typed parameters; the L3 helper uses an allowlist, HMAC, nonce and UAC; agent scopes; device/UNC/ADS/8.3/`..` paths refused | `test_static_rules.py`, `test_fuzz_tool_args.py` (every tool model, 400 hostile paths, templates), `test_elevation.py`, `test_agent_permissions.py` | F-06 |
| **Supply chain** | Malicious package or model | `uv.lock` pinned; one-time advisory check (pip-audit, 77 packages: **0 known vulnerabilities**, 2026-11-20); models pinned by URL and checksum; licence audit | `scripts/license_audit.py`, `THIRD_PARTY_LICENSES.md` | Advisory DB coverage; re-run before release (Phase 18) |
| **Local attacker / other apps** | Another process sends commands | No network listener; the single-instance pipe is user-only, rejects remote clients and accepts only "focus" | `test_hardening.py::test_single_instance_pipe_is_user_only`, `test_single_instance*` | Same-user malware (out of scope) |
| **Prompt injection** (docs/12 §6) | Web, documents, OCR or transcripts tell the model to act | One guard for all outside content; provenance graph per turn (`TurnOrigin.graph`, `provenance` trace events); UNTRUSTED origin forces ask with the source; plans fixed and unable to carry tool calls | **36 cases, 0 unapproved actions** (33 asked and declined, 3 stopped by their own checks) | A user who approves an injected action despite the warning |

## Re-verified requirements
- **NFR-SEC-001:** never elevated; per-operation helper (`test_jarvis_running_elevated_refuses_changes`, `test_elevation.py`).
- **NFR-SEC-002 / 003:** single executor path and no shell (static rules, including the new agent rule).
- **NFR-SEC-004:** no listening ports (new live test).
- **NFR-SEC-005:** secrets only in Credential Manager; seeded-secret scan of the log file and the raw DB bytes.
- **NFR-SEC-006:** injection corpus and uniform wrapping.
- **NFR-SEC-007:** hash chain, with a verification dialog.
- **NFR-PRV-001:** no telemetry, and only known destinations in code and config (new test).
- **NFR-PRV-002 / 003:** unchanged (Phases 8/9 tests).
- **NFR-PRV-004:** all folders under the data root (new test).
- **NFR-PRV-005:** no online provider; Ollama runs with `OLLAMA_NO_CLOUD=1`.

## Dependency and licence audit
- **Vulnerabilities:** `pip-audit` ran once via `uvx` (temporary, removed afterwards; owner-approved network lookup) on the 77 locked packages: no known vulnerabilities.
- **Licences:** see `THIRD_PARTY_LICENSES.md`. Ten items are flagged, and all are assessed there:
  - GPL programs (FFmpeg, Git, piper-tts) run as separate processes;
  - LGPL/MPL libraries are used unmodified;
  - the Piper voice is CC BY-SA (attribution kept);
  - the "Hey Jarvis" wake-word model is CC BY-NC-SA, so personal use only.
