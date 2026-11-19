# Next Step

## Phase 5: Permission and tool execution engine
Prompt: [prompts/05_PERMISSION_AND_TOOL_ENGINE.md](prompts/05_PERMISSION_AND_TOOL_ENGINE.md)

### Goal
Build the security core that every later capability (Windows control, browser, files, dev agent) must pass through. The LLM may only *propose* actions; this layer validates and enforces them.
- Tool contracts and registry, and one `ToolExecutor` pipeline: validate → policy decision → approval → run with limits → redact → audit. Nothing else may call a tool.
- `PermissionManager` with three levels (L1 read, L2 normal, L3 elevated), a policy file with checksum, and saved "always" grants that you can revoke.
- `PathGuard`: authorised folders, a sensitive-location denylist, and protection against `..`, junctions, alternate data streams, UNC paths and 8.3 short-name tricks.
- Approvals: a dialog or inline chat card showing a preview, risks and an untrusted-source warning; Deny is the default for destructive actions; requests time out after 5 minutes.
- Hash-chained, append-only audit log with *Verify integrity*.
- Secrets in Windows Credential Manager via `keyring`; never logged.
- Permissions page and Activity page.
- A first set of **read-only** tools to prove the pipeline: `fs.list`, `fs.stat`, `fs.read_text`, `sys.info`. They are runnable from a developer-only "Run tool" panel. The LLM does not call tools until Phase 6.

### Prerequisites
- [x] Phases 1–4 completed; `scripts\check.ps1` passes; live chat tests pass on qwen3:4b-instruct.
- [ ] Owner go-ahead. One new dependency: `keyring` (MIT). No downloads.
- [ ] During the phase: choose which folders JARVIS may read (first-run dialog; defaults are listed in `docs/12` §3).

### Acceptance criteria
- FR-SEC-001…010, 013, 014 marked with evidence; NFR-SEC-002/003/005/007 verified by tests.
- A static test proves only the executor calls `Tool.run`, and no tool accepts a raw command string.
- PathGuard attack-case tests pass; the audit chain detects tampering; approvals never block other tasks.
- `scripts\check.ps1` passes; status files updated; completion report delivered.

### How to start
Say **START NEXT MODULE**, or in a new session paste `prompts/00_MASTER_ORCHESTRATION.md` and then say **START NEXT MODULE**.
