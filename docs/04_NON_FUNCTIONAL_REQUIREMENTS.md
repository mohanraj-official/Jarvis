# 04 — Non-Functional Requirements

ID format `NFR-<AREA>-<NNN>`. Each has a measurable target and a verification method. Targets apply to the audited laptop ([05](05_HARDWARE_AUDIT.md)) on AC power unless stated.

## Performance and responsiveness (PERF)

| ID | Requirement | Target | Verification |
|---|---|---|---|
| NFR-PERF-001 | GUI thread never blocks | No event-loop stall > 100 ms during inference, downloads, automation, STT | UI stall watchdog (timer drift probe) in debug builds + pytest-qt test |
| NFR-PERF-002 | Cold start to usable main window | ≤ 3 s (excluding model load) | Startup timing log |
| NFR-PERF-003 | Hotkey to floating window visible and focused | ≤ 300 ms when app is running | Manual + timing log |
| NFR-PERF-004 | Idle memory of JARVIS process (UI + core, no models) | ≤ 400 MB | psutil in System Monitor |
| NFR-PERF-005 | Idle CPU (no wake word) | < 1 % averaged over 60 s | psutil sample |
| NFR-PERF-006 | Model inference does not starve the laptop | Default ≤ 4 inference threads, runner process below-normal priority | Benchmark with concurrent typing test |
| NFR-PERF-007 | Chat first token (Balanced profile, warm model, < 500-token prompt) | ≤ 4 s | Benchmark script |
| NFR-PERF-008 | Cancellation latency | Generation stops ≤ 1 s; tasks reach terminal state ≤ 3 s | Automated tests |
| NFR-PERF-009 | Wake-word listening CPU | ≤ 5 % of one core | Measured in Phase 9 |
| NFR-PERF-010 | FTS search latency | ≤ 300 ms for 10 k memory items + 100 k message rows | Seeded DB benchmark |

## Reliability (REL)

| ID | Requirement | Target |
|---|---|---|
| NFR-REL-001 | No data loss on crash | SQLite WAL mode; settings written atomically (temp file + replace) |
| NFR-REL-002 | Interrupted tasks are detected | All `RUNNING` tasks become `INTERRUPTED` at next start |
| NFR-REL-003 | External dependency failures are contained | Ollama/FFmpeg/Playwright absence or crash shows a status and never crashes the app |
| NFR-REL-004 | Worker process supervision | Crashed STT/TTS worker restarts with back-off (max 3 in 5 min), then reports *Unavailable* |
| NFR-REL-005 | Graceful shutdown | All child processes terminated (process-tree kill) within 10 s |
| NFR-REL-006 | DB migrations safe | Backup before migration; failure rolls back and keeps old DB |

## Security (SEC)

| ID | Requirement | Target |
|---|---|---|
| NFR-SEC-001 | Least privilege | App process never elevated; elevated helper lives per operation only |
| NFR-SEC-002 | Single execution path | 100 % of tool calls pass through `ToolExecutor` (static + runtime test) |
| NFR-SEC-003 | No arbitrary shell | No tool accepts a raw command string |
| NFR-SEC-004 | Local services bind to loopback only | Ollama on `127.0.0.1`; JARVIS opens no listening ports except the single-instance named pipe/local socket |
| NFR-SEC-005 | Secrets handling | Credentials only in Windows Credential Manager; redaction in logs verified by test |
| NFR-SEC-006 | Untrusted content isolation | Web/document/OCR text wrapped and labelled; cannot trigger tool execution without user-originated intent |
| NFR-SEC-007 | Audit integrity | Hash-chained audit log; verification command |

## Privacy (PRV)

| ID | Requirement | Target |
|---|---|---|
| NFR-PRV-001 | No telemetry | No analytics or crash-report uploads; outbound connections only to user-initiated targets and model downloads |
| NFR-PRV-002 | Inspectable memory | Everything JARVIS remembers is viewable, editable, deletable and exportable |
| NFR-PRV-003 | Audio privacy | Microphone audio not stored unless debug recording enabled; mic state always visible |
| NFR-PRV-004 | Data locality | All data under the data root on local disk |
| NFR-PRV-005 | Online integrations opt-in | Disabled by default; UI shows when any online provider is active |

## Maintainability (MNT)

| ID | Requirement | Target |
|---|---|---|
| NFR-MNT-001 | Code style | ruff lint + format clean; type hints on public APIs |
| NFR-MNT-002 | Module boundaries | UI imports core only through `ui.bridge`; services never import UI (import-linter style test) |
| NFR-MNT-003 | Test coverage | ≥ 80 % lines for `core`, `security`, `tools`, `data`; ≥ 60 % overall |
| NFR-MNT-004 | Single sources of truth | Dependencies: `pyproject.toml`; settings: `core/config.py`; tool specs: registry; permissions: `config/permission_policy.toml` + DB grants; agents: `config/agents.toml`; schema: migrations |
| NFR-MNT-005 | Documentation updated per milestone | Status files and affected docs updated before a module is marked complete |
| NFR-MNT-006 | Dependency discipline | Every new dependency recorded in [07](07_TECHNOLOGY_STACK.md) with license |

## Usability (USE)

| ID | Requirement | Target |
|---|---|---|
| NFR-USE-001 | Everyday simplicity | Common tasks reachable in ≤ 2 clicks or one hotkey |
| NFR-USE-002 | Honest states | Every async action shows pending/progress/success/failure |
| NFR-USE-003 | Meaningful errors | Errors state what happened, why (if known) and what to do |
| NFR-USE-004 | Accessibility | Full keyboard operation; contrast ≥ 4.5:1 for text; respects Windows "reduce animations" |
| NFR-USE-005 | Advanced information hidden by default | Technical details behind "Advanced" disclosure |

## Portability and cost (CST)

| ID | Requirement | Target |
|---|---|---|
| NFR-CST-001 | Zero mandatory cost | No required paid service, key, or license |
| NFR-CST-002 | License compliance | Every dependency and model license recorded; non-commercial model licenses flagged |
| NFR-CST-003 | Platform | Windows 11 x64 (primary). No WSL/Docker requirement |
| NFR-CST-004 | Offline operation | Core chat, memory, system tools, voice and media work with no internet after setup |
