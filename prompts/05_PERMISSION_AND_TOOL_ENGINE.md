# Phase 5 — Permission and Tool Execution Engine

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Build the security core every later capability depends on: tool contracts, registry, the single `ToolExecutor` pipeline, `PermissionManager` with policy file and grants, `PathGuard`, `ApprovalService` with UI approval dialog/cards, hash-chained `AuditLog`, secrets via keyring, resource limits, Permissions page and Activity page. Ship a small set of **L1 read-only tools** (`fs.list`, `fs.stat`, `fs.read_text`, `sys.info`) to prove the pipeline, plus a developer-only "Run tool" panel in Advanced settings to exercise tools manually.

## 2. Documentation to read
`docs/11` (all), `12` (all), `09` M05, `10` (tool_calls, approvals, permission_grants, audit_log, workspaces), `13` §4.4, §4.7, `14` (WAITING_APPROVAL), checklist SEC.

## 3. Preconditions
- [ ] Phases 1–4 *Completed*; tests pass.

## 4. Dependencies
`keyring` (MIT). Nothing else.

## 5. Files
```
src/jarvis/contracts/{tools,approvals,policy}.py
src/jarvis/tools/{base,registry,executor,limits}.py
src/jarvis/tools/builtin/{fs_read,sysinfo}.py
src/jarvis/security/{permissions,policy,paths_guard,approvals,audit,redact,secrets,origin}.py
config/permission_policy.toml            (defaults from docs/12 §2, sensitive denylist §3)
src/jarvis/data/migrations/0004_security.sql
src/jarvis/data/repos/{tool_calls,approvals,grants,audit,workspaces}.py
src/jarvis/ui/components/{approval_dialog,approval_card,action_card}.py
src/jarvis/ui/pages/{permissions,activity}.py
tests/security/*, tests/contract/test_tools.py, tests/unit/security/*, tests/ui/test_approvals.py
```

## 6. Depends on
Phase 1 (DB, TaskManager WAITING_APPROVAL state, EventBus), Phase 2 (dialogs, pages), Phase 4 (chat shows action/approval cards; conversation_id in context).

## 7. Interfaces
Exactly `docs/11` §1–3, §6 and `docs/09` M05. Pipeline order `docs/11` §3.1 is normative.

## 8. Implementation requirements
1. `ToolSpec` validation at registration (name regex, strict input model, preview required for DESTRUCTIVE/batch, timeout > 0, unique).
2. Executor pipeline steps 1–8; every outcome (including validation errors and denials) produces a `tool_calls` row and audit entry.
3. Policy file loaded and validated at startup (schema, checksum shown in UI); grants table for "always" decisions; in-memory session grants cleared on restart and on emergency stop (Ph16).
4. Decision function is pure: `(spec, args, ctx, policy, grants, scope) → PolicyDecision(effect, reasons, allowed_decisions)`; exhaustive table-driven tests.
5. PathGuard per `docs/12` §3: canonicalisation, junction/symlink resolution, ADS/device/UNC rejection, denylist precedence over allowlist, access kinds read/write/delete. First-run onboarding dialog to choose authorised locations (defaults listed in `docs/12` §3).
6. ApprovalService: publishes `approval.requested`, sets task `WAITING_APPROVAL`, awaits Future with 5 min timeout; UI resolves via bridge. Approval shows card inline in chat (when conversation context) or dialog otherwise; tray notification while pending. `Enter` never maps to Allow for destructive.
7. Origin tracking scaffolding (`security/origin.py`): ExecutionContext.origin computed from conversation trust state; UNTRUSTED forces ask (full injection suite in Ph16).
8. AuditLog: canonical JSON, sha256 chain, triggers block UPDATE/DELETE, `verify()` returns first broken seq.
9. Redaction applied to args/results stored; output truncation to 64 KB for LLM.
10. Secrets service wrapping keyring (`jarvis:<name>`); never logged.
11. Limits module (`docs/12` §9) configurable within hard bounds.
12. Permissions page: Locations (add/remove/access level), Grants (revoke), Apps & Domains lists (empty for now, editable), Policy (read-only + checksum). Activity page: virtualised table, filters, detail, Verify integrity.
13. Chat integration (no LLM tool use yet): the user can invoke tools from the dev "Run tool" panel only; LLM tool loop arrives in Phase 6.

## 9. UI/UX
`docs/13` §4.4 and §4.7. Approval dialog must show: request title, user intent, rationale (labelled), risks, preview list, untrusted sources banner, allowed buttons only.

## 10. Security (core of this phase)
- Static test: no module calls `Tool.run` except `executor.py` (AST scan).
- No tool accepts raw command strings (spec scan for fields named `command`/`cmd`/`shell` of type str → fail).
- Denylist cannot be modified from UI; policy file changes detected by checksum and logged.

## 11. Error handling
All `ErrorCode`s produced in the right situations (tests for each); approval timeout → `E_USER_REJECTED` with hint; policy file invalid → app starts in "safe mode" (L1 only) with banner.

## 12. Async
Approval waits must not block other tasks; multiple pending approvals queue in UI; cancellation of a waiting task dismisses its approval.

## 13. Unit tests
decision table (levels × risks × scope × grants × origin); PathGuard attack cases (`..`, junction to `C:\Windows`, `\\?\`, `file.txt:stream`, UNC, 8.3 short names, case variants); redaction; audit chain build/verify/tamper; limits.

## 14. Integration tests
executor end-to-end with fake tool requiring approval (allow once / session / always / deny / timeout); grants persistence & revocation; Activity page shows rows; fs tools read inside/outside scope; audit verify after 1 000 entries.

## 15. Acceptance criteria
FR-SEC-001…010, 013, 014 with evidence; NFR-SEC-002/003/005/007 verified by tests.

## 16. Documentation
`docs/11`, `docs/12` adjustments (any new defaults), `docs/10` final SQL, status files, checklist, `NEXT_STEP.md` → Phase 6.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
