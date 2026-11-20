# Implementation Checklist

Tracks every requirement ID from `docs/03` and `docs/04`. Status vocabulary: **Planned** · **Implemented & tested** · **Implemented, not fully tested** · **Experimental** · **Unavailable (hardware)** · **Blocked** · **Deferred**.
Evidence = test name, manual record (`tests/manual/phaseNN.md`) or measurement. A row may move to *Implemented & tested* only with evidence.

Last updated: 2026-11-19 (Phase 3 complete).


## FND — Foundation (Phase 1)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-FND-001 | Project uses a single `pyproject.toml` with a lockfile (`uv.lock`) and optional dependency groups | P0 | 1 | Implemented & tested | `pyproject.toml` + `uv.lock`; `uv sync` (manual M1-03) |
| FR-FND-002 | Python 3.13 x64 virtual environment managed by uv | P0 | 1 | Implemented & tested | CPython 3.13.18 in `.venv` (M1-02); `test_audit_writes_environment_json` asserts 3.13 |
| FR-FND-003 | Central path resolution (`jarvis.core.paths`) for data, logs, models, config | P0 | 1 | Implemented & tested | `core/paths.py`; `tests/unit/test_paths_and_ids.py` |
| FR-FND-004 | Typed settings schema (pydantic) persisted to `data/settings.toml` with validation and defaults | P0 | 1 | Implemented & tested | `core/config.py`; `tests/unit/test_config.py` (corrupt/invalid/atomic/listeners); `test_corrupt_settings_still_start` |
| FR-FND-005 | Structured logging (JSON lines file + console) with rotation and secret redaction | P0 | 1 | Implemented & tested | `core/logging.py`, `core/redact.py`; `tests/unit/test_redaction_and_logging.py` |
| FR-FND-006 | Core runtime: one asyncio loop on a dedicated core thread with start/stop lifecycle | P0 | 1 | Implemented & tested | `core/runtime.py`; `test_runtime_start_submit_stop`, `test_shutdown_hooks_run_in_reverse_and_tasks_are_cancelled` |
| FR-FND-007 | Typed in-process event bus (publish/subscribe) usable from core and UI bridge | P0 | 1 | Implemented & tested | `core/events.py`; `tests/unit/test_events_and_capabilities.py` (glob, unsubscribe, isolation, cross-thread order) |
| FR-FND-008 | Minimal task runner: submit, progress, cancel, timeout, states per [14](docs/14_TASK_EXECUTION_DESIGN.md) | P0 | 1 | Implemented & tested | `tasks/`; `tests/integration/test_task_manager.py` (cancel < 1 s, timeout, forced cancel, tree kill), `test_task_logic.py` |
| FR-FND-009 | SQLite database layer with forward-only numbered migrations and pre-migration backup | P0 | 1 | Implemented & tested | `data/migrate.py`, `data/db.py`; `tests/integration/test_migrations_and_db.py` (backup, restore, checksum refusal) |
| FR-FND-010 | Environment audit script writes `data/environment.json` | P1 | 1 | Implemented & tested | `scripts/audit_environment.py`; `test_audit_writes_environment_json` (< 30 s; actual ~1.5 s) |
| FR-FND-011 | Single-instance guard (second launch focuses the first) | P0 | 1 | Implemented & tested | `core/single_instance.py`; `test_single_instance_and_focus_message`, `test_pipe_ignores_other_messages`, `test_second_instance_exits_zero` |
| FR-FND-012 | Test infrastructure: pytest, pytest-asyncio, pytest-qt, coverage, ruff | P0 | 1 | Implemented & tested | `scripts/check.ps1`: ruff PASS, format PASS, 319 tests passed (pytest-qt deferred to Ph2, see docs/07 §1.1) |
| FR-FND-013 | Crash handler logs unhandled exceptions from all threads and shows a safe error dialog | P0 | 1 | Implemented & tested | `core/crash.py` + loop handler; `test_thread_crash_is_logged_with_trace_id`, `test_loop_exception_handler_publishes_app_state`, `test_unexpected_exception_gets_trace_id` |

## UI — Desktop application (Phase 2, extended by later phases)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-UI-001 | Main window with sidebar navigation, header (model/task status), content area | P0 | 2 | Implemented & tested | `ui/app_window.py`; `test_window_shows_only_implemented_pages`; cold start to UI ready 1.4 s (`scripts/measure_ui.py`) |
| FR-UI-002 | Design system: tokens (color, spacing, type, radius, motion) and reusable components | P0 | 2 | Implemented & tested | `ui/theme/*`, `ui/components/*`; `tests/ui/test_design_system.py` (no colour literals, QSS uses palette only, WCAG AA) |
| FR-UI-003 | Dark theme (default) and light theme, switchable at runtime | P1 | 2 | Implemented & tested | `test_theme_switch_via_settings` (runtime switch, persisted) |
| FR-UI-004 | System tray icon with menu: Open, Floating assistant, Pause listening, Turn off JARVIS | P0 | 2 | Implemented, not fully tested | `ui/tray.py`: Open / Floating assistant / Turn off JARVIS + state icon. Not shown yet: *Pause listening* (Ph9), *Stop everything* (Ph16). Owner tray check pending (`tests/manual/phase02.md` M2-03) |
| FR-UI-005 | Global hotkey (default `Ctrl+Alt+J`, configurable) toggles floating assistant | P0 | 2 | Implemented & tested | `ui/hotkey.py` (RegisterHotKey); `test_live_global_hotkey_fires_and_conflicts_are_reported`; hotkey→window 26 ms |
| FR-UI-006 | Floating assistant window: compact chat, always-on-top optional, `Esc` hides | P0 | 2 | Implemented & tested | `ui/floating.py`; `test_floating_window_toggle_and_escape` |
| FR-UI-007 | Minimise/close-to-tray behaviour configurable | P0 | 2 | Implemented & tested | `test_close_hides_to_tray_or_quits` |
| FR-UI-008 | Navigation shows only implemented pages; capabilities registry drives visibility | P0 | 2 | Implemented & tested | `ui/page_registry.py` + capabilities; `test_window_shows_only_implemented_pages` |
| FR-UI-009 | Toast/inline notification component and Windows notifications | P0 | 2 | Implemented, not fully tested | Toasts: `test_toasts_stack_and_errors_persist`, `test_failed_task_produces_toast`. Windows tray notifications are wired but only checked manually (M2-04) |
| FR-UI-010 | Settings page (general, appearance, hotkey, startup, data location) bound to settings schema | P0 | 2 | Implemented & tested | `ui/pages/settings.py`; theme/hotkey/close-to-tray/log level/watchdog/autostart; `test_invalid_hotkey_is_rejected_inline`, `test_theme_switch_via_settings` |
| FR-UI-011 | Empty, loading and error states for every page | P0 | 2 | Implemented, not fully tested | Empty/loading/error states on all four pages; reviewed in screenshots `tests/manual/screenshots/` |
| FR-UI-012 | Keyboard accessibility: tab order, focus rings, shortcuts list (`Ctrl+/`) | P1 | 2 | Implemented, not fully tested | Ctrl+1/2/3/, and Ctrl+/ (`test_keyboard_navigation_shortcuts`), focus rings, accessible names; full keyboard walk-through pending (M2-06) |
| FR-UI-013 | Start with Windows option (per-user Run key, no admin) | P1 | 2 | Implemented, not fully tested | `core/autostart.py` (HKCU Run); `test_autostart_round_trip_on_a_test_key`; real toggle + sign-in check pending (M2-05) |
| FR-UI-014 | System Monitor page (CPU, RAM, disk, JARVIS process, model memory) | P1 | 2 | Implemented & tested | `ui/pages/system_monitor.py`; `test_system_monitor_samples_real_values` (stops polling when hidden) |
| FR-UI-015 | DPI-correct rendering at 100/125/150 % | P0 | 2 | Implemented, not fully tested | High-DPI PassThrough; renders at 125 % reviewed; on-screen check at your 125 % display pending (M2-02) |

## BRN — AI model engine (Phase 3)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-BRN-001 | `LLMProvider` abstraction (chat, stream, structured output, tool calling, embeddings, list/pull/delete models, health) | P0 | 3 | Implemented & tested | `brain/providers/base.py` + `ollama.py`; contract suite `tests/contract/test_provider.py`: fake + live on qwen3:1.7b and qwen3:4b-instruct (12 live passed) |
| FR-BRN-002 | Ollama provider using its local HTTP API (`127.0.0.1:11434`) via httpx | P0 | 3 | Implemented & tested | Loopback-only enforced (`ensure_loopback`, `trust_env=False`); `test_remote_hosts_refused` |
| FR-BRN-003 | Ollama lifecycle detection: not installed / installed-not-running / running; can start `ollama serve` as a managed child | P0 | 3 | Implemented & tested | `integrations/ollama_runtime.py`; `tests/integration/test_ollama_runtime.py` (managed start/stop/env, external never stopped, not installed, crash on start) |
| FR-BRN-004 | Model profiles: Fast, Balanced (default), Quality, Vision, Embedding — mapped to concrete model tags in settings | P0 | 3 | Implemented & tested | Profiles in settings; `set_profile` validates capability; `test_profile_validation`, `test_request_options_and_think_flag` |
| FR-BRN-005 | Streaming token generation with cancellation | P0 | 3 | Implemented & tested | `test_stream_cancellation_is_fast` < 1 s, live on both models |
| FR-BRN-006 | Structured output via JSON schema with validation and one repair retry | P0 | 3 | Implemented & tested | JSON-schema `format` + 1 repair retry; `test_structured_repairs_once_then_fails`; live structured passes; benchmark JSON case valid on both models |
| FR-BRN-007 | Native tool-calling support when model supports it, JSON-schema fallback otherwise | P0 | 3 | Implemented & tested | Native tools (live: get_weather called) + JSON-plan fallback (`test_tool_call_fallback_uses_json_plan_and_drops_unknown_tools`) |
| FR-BRN-008 | Context window management: token estimation, truncation strategy, summarise-older-turns | P0 | 3 | Implemented & tested | `brain/tokens.py` + `chat/context.py` budgeting (25 % kept for the answer, newest message always kept); rolling summaries: `test_context_order_and_budget`, `test_oversized_newest_message_is_kept_truncated`, `test_summary_replaces_covered_history`, `test_long_conversation_gets_summarised` |
| FR-BRN-009 | Resource guard: only one heavy model resident; `keep_alive` control; unload on idle (default 10 min) | P0 | 3 | Implemented & tested | keep_alive 10m, unload of other large models, memory check; `test_single_heavy_model_rule`, `test_memory_guard` |
| FR-BRN-010 | Model Manager page: catalog entries with size, RAM need, license, category; download with progress, cancel, verify; delete | P0 | 3 | Implemented & tested | Models page + `download/delete`: disk check, one at a time, progress, cancel, verify; `test_downloads_run_one_at_a_time`, `test_download_cancel`, UI `test_download_shows_progress_and_installs`; 3 real downloads |
| FR-BRN-011 | Benchmark command measuring tokens/s, first-token latency, RAM for installed models | P1 | 3 | Implemented & tested | `run_benchmark` (load, first token, tok/s, prompt tok/s, peak RSS, done_reason, JSON check); results in `docs/06` §0 |
| FR-BRN-012 | Inference thread cap and below-normal priority for model runner | P1 | 3 | Implemented & tested | num_thread=4 default (setting); managed server below-normal priority (runtime test) |
| FR-BRN-013 | Optional online provider interface (disabled by default, no key required for core) | P2 | 3 | Planned | Provider protocol allows it; no online provider implemented (none required) |

## CHT — Chat and conversation (Phase 4)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-CHT-001 | Conversation view with streaming Markdown rendering (code blocks with copy) | P0 | 4 | Implemented & tested | `test_send_streams_and_renders_markdown` (Markdown, code-block copy, not clipped); live `test_live_answer_follow_up_title_and_stop` |
| FR-CHT-002 | Message input: multiline, `Enter` send, `Shift+Enter` newline, history recall | P0 | 4 | Implemented & tested | `test_send_streams_and_renders_markdown` (Enter sends), `test_up_arrow_recalls_last_message`; Shift+Enter via `TextArea` (Phase 2 tests) |
| FR-CHT-003 | Stop generation button; regenerate; edit-and-resend last user message | P0 | 4 | Implemented & tested | `test_stop_button_cancels`; `test_stop_keeps_partial_answer`, `test_regenerate_and_edit_supersede`, `test_busy_conversation_rejects_second_message`; live stop 5–8 ms |
| FR-CHT-004 | Conversations persisted (create, rename, archive, delete, search by title/content) | P0 | 4 | Implemented & tested | `test_search_list_archive_delete_export`, `test_renamed_title_is_never_overwritten`, `test_interrupted_stream_marked_cancelled_on_start` (restart); conversation list UI |
| FR-CHT-005 | Attachments: text/code/PDF/image files (size-limited) added to context via read-only tools | P1 | 4 | Implemented & tested (text, code, PDF); images Planned (Phase 10) | `test_read_text_attachment_and_limits`, `test_read_pdf_with_and_without_text`, `test_attachments_are_wrapped_as_untrusted_and_spoofing_neutralised`, `test_attachment_reaches_prompt_as_untrusted` |
| FR-CHT-006 | Current model indicator and quick profile switch in the composer | P0 | 4 | Implemented & tested | `test_chat_enabled_when_engine_ready` (model label); `test_profile_switch_per_conversation` |
| FR-CHT-007 | System prompt assembly from persona + user instructions (MEM) + context | P1 | 4 | Implemented & tested (persona + context); memory section Implemented (Phase 8) | `test_persona_is_honest_and_stable_within_a_day`, `test_context_order_and_budget`, `test_summary_replaces_covered_history`, `test_long_conversation_gets_summarised` |
| FR-CHT-008 | Error messages for provider unavailable/timeouts with retry action | P0 | 4 | Implemented & tested | `test_error_answer_offers_models_page`, `test_provider_error_is_recorded_and_published`, `test_chat_unavailable_without_engine`; Regenerate acts as retry |
| FR-CHT-009 | Export conversation as Markdown | P2 | 4 | Implemented & tested | `test_search_list_archive_delete_export` |

## SEC — Permissions, tools and security (Phases 5 and 16)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-SEC-001 | Tool registry with typed specs (name, schemas, level, risk flags, timeout) | P0 | 5 | Implemented & tested | `tools/registry.py` + `tools/base.py validate_spec`; `tests/contract/test_tools.py` (contract per tool, bad specs refused, unique names, name format) |
| FR-SEC-002 | Central `ToolExecutor` is the only path to run tools (validate → authorise → approve → execute → audit) | P0 | 5 | Implemented & tested | `tools/executor.py`; `tests/integration/test_executor.py` (13); static `test_only_the_executor_calls_tool_run`, `test_executor_calls_run_exactly_once` |
| FR-SEC-003 | `PermissionManager` evaluates level, risk, scope (paths/apps/domains), policy and grants | P0 | 5 | Implemented & tested | `security/permissions.py decide()`; `tests/unit/security/test_permissions.py` decision table (23 cases) + scoped grants, deny codes, safe mode |
| FR-SEC-004 | Approval flow with preview, "allow once / for this session / always (where permitted) / deny" | P0 | 5 | Implemented & tested | `security/approvals.py`, `ui/components/approval_dialog.py`; `test_destructive_tool_preview_session_grant_and_revoke`, `test_approval_timeout_denies`, `test_cancelling_a_waiting_call_withdraws_the_approval`, `tests/ui/test_approvals.py` |
| FR-SEC-005 | Authorised-locations model (workspaces) and sensitive-path denylist | P0 | 5 | Implemented & tested | `security/paths_guard.py`, `workspaces`; `tests/unit/security/test_paths_guard.py` (24 attack cases incl. junction into C:\Windows, 8.3 names, ADS, UNC, `..`) |
| FR-SEC-006 | Audit log (append-only, hash-chained) of every tool call and decision | P0 | 5 | Implemented & tested | `security/audit.py`; `test_audit_chain_detects_tampering_after_1000_entries` (triggers block UPDATE/DELETE; edit after dropping trigger detected at the exact entry) |
| FR-SEC-007 | Timeouts and cancellation enforced for every tool | P0 | 5 | Implemented & tested | spec `timeout_s` enforced with `asyncio.timeout`, task cancellation; `test_validation_timeout_unknown_and_output_truncation`, `test_cancelling_a_waiting_call_withdraws_the_approval` |
| FR-SEC-008 | Permissions dashboard: view/revoke grants, policy, recent decisions | P0 | 5 | Implemented & tested | `ui/pages/permissions.py`; `test_permissions_page_add_toggle_remove_location`; grants revoke `test_destructive_tool_preview_session_grant_and_revoke` |
| FR-SEC-009 | Activity Logs page: searchable audit/tool history | P0 | 5 | Implemented & tested | `ui/pages/activity.py`; `test_activity_page_lists_calls_and_verifies_audit` |
| FR-SEC-010 | No arbitrary shell tool; command execution only via allowlisted command templates | P0 | 5 | Implemented & tested | command templates only (no shell); registration refuses raw-command fields; template injection tests |
| FR-SEC-011 | Elevated helper: separate process launched with UAC per request, fixed operation allowlist, signed request | P0 | 6 | Implemented, not fully tested | `security/elevation/*`; `tests/security/test_elevation.py` (signature, freshness, replay, allowlist, signed results, private folder ACL). Real UAC run pending (M6-03) |
| FR-SEC-012 | Prompt-injection defences: untrusted-content tagging, no tool calls derived solely from untrusted content without user confirmation | P0 | 16 | Implemented & tested | `security/injection_guard.py` + untrusted listings + provenance graph; corpus 36 cases, 0 unapproved actions (`tests/security/test_injection_corpus.py`) |
| FR-SEC-013 | Secrets in Windows Credential Manager via keyring; never in logs, DB or prompts | P0 | 5 | Implemented & tested | `security/secrets.py` (keyring → Windows Credential Manager, `jarvis:<name>`); `test_secret_round_trip_is_namespaced_and_never_logged`, `test_secrets_are_redacted_from_records` |
| FR-SEC-014 | Resource limits per tool (max file size, max files per batch, max output bytes) | P0 | 5 | Implemented & tested | `tools/limits.py` + `[security]` settings with hard bounds; `test_validation_timeout_unknown_and_output_truncation` (64 KB-style truncation, read size limit), `test_truncate_output_shrinks_longest_strings_and_lists` |
| FR-SEC-015 | Emergency stop: one action cancels all tasks and pauses automation | P0 | 16 | Implemented & tested | `security/emergency_stop.py`, Ctrl+Alt+Shift+J / tray / banner Resume; 0.03–0.05 s; works with a busy core (`test_emergency_stop.py`, `test_security_ui.py`) |
| FR-SEC-016 | Dependency and license audit script | P1 | 16 | Implemented & tested | `scripts/license_audit.py` → `THIRD_PARTY_LICENSES.md` (77 packages, models, external tools; 10 flagged and assessed); pip-audit 0 vulnerabilities |

## SYS — Windows system agent (Phase 6)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-SYS-001 | List/search installed and running applications | P0 | 6 | Implemented & tested | `apps.list` (shell:AppsFolder, 118 apps in 0.85 s), `procs.list`; `test_launch_and_close_notepad`, `test_sc05_disk_and_ram_are_real_values` |
| FR-SYS-002 | Launch applications (allowlist + Start-menu resolution), focus, close gracefully | P0 | 6 | Implemented & tested | `apps.launch` (by AppUserModelID, granted per app), `apps.focus`, `apps.close` (WM_CLOSE + 5 s); real Notepad launch/close test (`live_desktop`) |
| FR-SYS-003 | Process inspection (CPU, RAM, path) | P0 | 6 | Implemented & tested | `procs.list` (memory, CPU), `procs.kill` (preview, refusals); `test_kill_refuses_windows_and_jarvis_processes` |
| FR-SYS-004 | File tools: list, read (text, size-capped), search, stat, create, write, append, copy, move, rename, mkdir | P0 | 6 | Implemented & tested | `fs.*` tools; `tests/integration/test_system_tools.py` (write never overwrites silently, rename/create/copy/search) |
| FR-SYS-005 | Delete via Recycle Bin by default; permanent delete only with explicit confirmation | P0 | 6 | Implemented & tested | `fs.delete` → Recycle Bin (`SHFileOperationW` + `FOF_ALLOWUNDO`, verified), `fs.delete_permanent` asks every time; `test_sc04_*`, `test_permanent_delete_asks_every_time_without_grants` |
| FR-SYS-006 | Batch operations with preview and undo journal (moves/renames/copies) | P1 | 6 | Implemented & tested | batch preview, journal (migration 0005), `fs.undo`, pause/cancel; `test_sc03_organise_downloads_preview_approve_verify_undo`, `test_cancelled_batch_journals_only_what_was_done`, UI Undo button test |
| FR-SYS-007 | System info: CPU, RAM, disks, battery, network status | P0 | 6 | Implemented & tested | `sys.info` (CPU, RAM used/free, disks used/free, network, battery, uptime); live SC-05 answer matched real values |
| FR-SYS-008 | Approved command templates (e.g. `git status`, `python -m pytest`) with argument validation | P0 | 6 | Implemented & tested | `config/command_templates.toml` + `cmd.run_template`; `tests/unit/tools/test_cmd_templates.py` (15 injection attempts), real python_version/git runs |
| FR-SYS-009 | UI Automation: list windows, inspect control tree, click/type into named controls | P1 | 6 | Implemented & tested | `uia.*` (pywinauto UIA); live test types into and clicks a test window (`live_desktop`), elevated windows refused |
| FR-SYS-010 | Permitted settings: volume, brightness, dark/light mode, default power plan query | P2 | 6 | Planned | P2, not built in Phase 6 (volume, brightness, theme, power plan) |
| FR-SYS-011 | Elevated operations via helper: winget install/uninstall by package ID, service start/stop from allowlist | P1 | 6 | Implemented, not fully tested | elevated helper + `elevated.*` tools; protocol/helper/client tests incl. real helper process (dry run, non-elevated). Real UAC install pending the owner's go-ahead (M6-03) |
| FR-SYS-012 | Open file/folder/URL with default handler (URL only http/https) | P0 | 6 | Implemented & tested | `sys.open_path` (programs asked every time), `sys.open_url` (http/https only); `test_open_url_and_executable_paths_are_guarded` |

## WEB — Browser automation (Phase 7)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-WEB-001 | Playwright session using installed Chrome (Edge as fallback, ADR-028) with isolated JARVIS profile | P0 | 7 | Implemented & tested | `BrowserService` (Chrome 157, Edge fallback, own profile); `tests/integration/test_browser_live.py` |
| FR-WEB-002 | Navigate, read page text, extract links/tables, screenshot | P0 | 7 | Implemented & tested | `web.open/read/extract_links/extract_table/screenshot`; `test_open_read_links_table` |
| FR-WEB-003 | Web search via a free, key-less method (search-engine HTML page through the browser) with result parsing | P0 | 7 | Implemented & tested | `web.search` (Bing default, DDG alternative) + parsers tested on saved real pages; live SC-06 (`test_live_sc06_search_the_web_and_summarise`) |
| FR-WEB-004 | Form filling from provided data with field mapping preview | P1 | 7 | Implemented & tested | `web.fill` with field→value preview; `test_sc07_fill_never_touches_password_or_card_and_submit_always_asks` |
| FR-WEB-005 | File downloads to `Downloads\JARVIS` with confirmation, size display and type checks | P1 | 7 | Implemented & tested | `web.download` to Downloads\JARVIS, asked every time, size/type/flag; `test_download_is_asked_flagged_and_never_opened` |
| FR-WEB-006 | Domain policy: allow/deny lists; block payment/credential fields from AI input | P0 | 7 | Implemented & tested | `security/web_policy.py` + `config/web_policy.toml`; unit tests (schemes, deny/allow/view-only, 12 sensitive-field cases, payment pages); live redirect block, view-only, payment refusal |
| FR-WEB-007 | Multi-step browser workflows with step verification (expected selector/text) | P1 | 7 | Implemented, not fully tested | per-step `expect_url_contains`/`expect_text` verification with screenshot on failure (used in the SC-07 test); no saved multi-step workflow runner |
| FR-WEB-008 | Visible (headed) mode by default for transparency; headless optional | P0 | 7 | Implemented & tested | `browser.headless = false` by default (tests run headless) |

## MEM — Personal memory (Phase 8)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-MEM-001 | Memory items: preference, instruction, fact, note, project — CRUD | P0 | 8 | Implemented & tested | `MemoryService` CRUD + validation (title ≤ 120, content ≤ 8 KB); Memory page; `test_crud_validation_and_events`, `test_memory_page_lists_edits_and_accepts`, `test_memory_create_validation` |
| FR-MEM-002 | FTS5 search over memories, messages and indexed documents | P0 | 8 | Implemented & tested | FTS5 over memories, messages, document chunks with sanitised queries; `test_unified_search_with_sources`, `test_fts_queries_*` |
| FR-MEM-003 | Assistant-suggested memories require user acceptance (default) | P0 | 8 | Implemented & tested | `memory.suggest` → pending suggestion → Accept/Edit/Reject (chat card + Suggestions tab); `test_assistant_suggestion_needs_acceptance`, `test_suggestion_lifecycle`, `test_chat_memory_cards` |
| FR-MEM-004 | Relevant memory retrieval injected into prompts with source attribution | P0 | 8 | Implemented & tested | memory section with `[id]` attribution, token budget, `PromptView.memory_ids`; `test_sc08_remember_view_use_edit_forget`, `test_relevant_for_prompt`, `test_prompt_section_attribution` |
| FR-MEM-005 | Projects: name, root path, notes; acts as authorised workspace candidate | P0 | 8 | Implemented & tested | Projects page; folder offers read access via Permissions flow; linked chats; `test_projects`, `test_projects_page` |
| FR-MEM-006 | Document indexing of chosen folders (txt, md, code, pdf, docx) incrementally, as background task | P1 | 8 | Implemented & tested | `DocumentIndexer` (txt/md/code/pdf/docx), sha256+mtime, pausable, checkpoint resume; `test_index_fixture_folder`, `test_change_detection`, `test_resume_after_interruption`, `test_encrypted_pdf_is_reported` |
| FR-MEM-007 | Export all memory (JSON + Markdown) and delete-all with confirmation | P0 | 8 | Implemented & tested | JSON + Markdown export; delete-all with counts, FTS rebuild, VACUUM, WAL checkpoint; `test_export`, `test_delete_all_leaves_no_rows_or_text` |
| FR-MEM-008 | Optional semantic search with local embeddings (only if evaluation shows benefit) | P2 | 8 | Not implemented (ADR-009 gate open) | `scripts/eval_memory_search.py`; awaiting ≥ 50 owner queries (ADR-009 result) |

## VOI — Voice (Phase 9)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-VOI-001 | Audio device selection (input/output) with live level meter | P0 | 9 | Implemented & tested | Voice page device selection by name + live level meter (`voice.level` 15 Hz); `test_voice_page_renders_and_explains`, `test_overlay_and_pill_follow_state` |
| FR-VOI-002 | Push-to-talk (hotkey and UI button) | P0 | 9 | Implemented & tested | `Ctrl+Alt+Space` hotkey (release polled 50 Hz) + composer mic button; `test_push_to_talk_and_empty_recordings`, `test_mic_button_turn_speaks_the_answer` |
| FR-VOI-003 | STT with faster-whisper in a supervised worker process | P0 | 9 | Implemented & tested | faster-whisper worker process (base.en / small), restart policy; `test_stt_worker_transcribes_fixtures` (WER ≤ 0.15), `test_stt_worker_restarts_after_crash`; transcript shown in composer before sending |
| FR-VOI-004 | TTS with Piper; Windows SAPI fallback | P0 | 9 | Implemented & tested | Piper (separate process) + Windows voices via WinRT (incl. Tamil voice when installed); `test_piper_produces_audio_and_stops_fast`, `test_windows_voice_produces_audio` |
| FR-VOI-005 | VAD-based end-of-utterance detection | P0 | 9 | Implemented & tested | streaming Silero VAD + `Endpointer` (700 ms, 30 s max); `test_endpointer_*`, `test_vad_endpoints_a_real_utterance` |
| FR-VOI-006 | Wake word "Hey Jarvis" (openWakeWord), off by default, clearly indicated when listening | P1 | 9 | Implemented & tested | openWakeWord models via onnxruntime, off by default, amber header pill; `test_wake_word_fires_only_on_hey_jarvis`, `test_wake_word_keeps_mic_open_and_kill_switch_closes_it`; real-room false accepts: owner check M9-05 |
| FR-VOI-007 | Barge-in: user speech interrupts TTS | P1 | 9 | Implemented & tested | barge-in (setting, off by default) stops playback and records; `test_barge_in_stops_speech_and_listens` (simulated) |
| FR-VOI-008 | Continuous conversation mode with idle timeout | P1 | 9 | Implemented, not fully tested | conversation mode listens `follow_up_s` (8 s) after each answer; covered by the state machine and NO_SPEECH path; live check M9-08 |
| FR-VOI-009 | Microphone kill switch (tray + hotkey); mic closed when disabled | P0 | 9 | Implemented & tested | tray item + `Ctrl+Alt+M`; closes the input stream in every state; `test_kill_switch_from_every_state`, `test_wake_word_keeps_mic_open_and_kill_switch_closes_it` |
| FR-VOI-010 | No audio stored by default; optional debug recording with retention | P0 | 9 | Implemented & tested | no audio stored by default; debug recording kept 24 h; `test_debug_recordings_are_off_by_default_and_purged` |

## VIS — Screen and vision (Phase 10)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-VIS-001 | Screenshot of full screen, monitor, window or region (user-initiated or approved) | P0 | 10 | Implemented & tested | `screen.capture` / Screenshot menu: screen, monitor, active window, window by title, region; `test_capture_window_ocr_and_exclusions` (live desktop), `test_region_selector_reports_physical_pixels` |
| FR-VIS-002 | OCR via Windows.Media.Ocr; fallback RapidOCR | P0 | 10 | Implemented & tested | Windows.Media.Ocr (ADR-016 accepted; RapidOCR not needed), ×2 upscale for small images; `test_ocr_accuracy_on_fixtures` (≥ 0.9 line similarity), `test_upscaling_keeps_boxes_in_original_pixels` |
| FR-VIS-003 | Image understanding via local VLM profile | P1 | 10 | Implemented & tested | Vision profile qwen3-vl:2b-instruct, ≤ 1024 px, labelled may be inaccurate; chat image attachments; `test_live_vision_model_reads_fixture_images` (33–41 s), `test_attached_image_is_described_once_as_untrusted` |
| FR-VIS-004 | "What's on my screen?" composite tool (capture → OCR → optional VLM) | P1 | 10 | Implemented & tested | `screen.what_is_here` (capture → OCR → model when needed); `test_what_is_here_uses_ocr_and_the_model_only_when_needed`; SC-09 voice part `test_sc09_voice_part_wake_word_transcript_and_screen_tools` |
| FR-VIS-005 | Screen capture is L1 but always visibly indicated; excluded windows list (password managers) | P0 | 10 | Implemented & tested | flash + header pill on every capture, assistant captures asked; excluded windows refused/blurred; `test_capture_event_shows_flash_and_pill`, `test_screen_request_is_asked_before_capturing`, `test_capture_window_ocr_and_exclusions` |

## DEV — Software development agent (Phase 11)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-DEV-001 | Workspaces: register project directories; all dev tools confined to them | P0 | 11 | Implemented & tested | dev workspaces (kind dev_project, read-and-change), JARVIS's own install refused; `test_register_overview_search_read`, `test_confinement_and_own_installation` |
| FR-DEV-002 | Codebase overview: file tree, language stats, key files, symbol search (ripgrep-style in Python) | P0 | 11 | Implemented & tested | overview (cached), search, Python symbols, numbered reads; `test_register_overview_search_read` |
| FR-DEV-003 | Propose edits as unified diffs; apply only after approval; backup before apply | P0 | 11 | Implemented & tested | diff/edits → validated proposal → DiffView / approval → backup + atomic write → revert; `test_propose_apply_revert_and_conflicts`, unit patch tests, `test_sc11_fix_through_chat_read_propose_apply` |
| FR-DEV-004 | Create projects from templates (Python package, FastAPI, static site, PySide6 app) | P1 | 11 | Implemented & tested | 4 templates, each with its own passing tests; `test_templates_generate_and_their_tests_pass`, `test_sc10_fastapi_project_with_uv_sync_and_tests` (real uv) |
| FR-DEV-005 | Run approved commands (tests, linters, scripts) with timeout, output capture, cancellation | P0 | 11 | Implemented & tested | dev.run via command templates, streamed output, timeout/cancel, pytest parsing; `test_run_tests_with_template_and_parse` |
| FR-DEV-006 | Git: status, diff, log, branch, add, commit; push/pull require confirmation | P0 | 11 | Implemented & tested | git status/diff/log/add/commit/branch/push/pull, push/pull asked every time with preview, never --force; `test_sc12_git_commit_and_push_to_local_remote`, `test_git_module_never_uses_unsafe_options` |
| FR-DEV-007 | GitHub: create repo/PR/issue via REST with user PAT in Credential Manager (optional) | P2 | 11 | Implemented, not fully tested | GitHub REST (repo/issue/PR) with token in Credential Manager; tested against a mock server (`tests/unit/dev/test_github.py`); not run against real GitHub (needs your token) |
| FR-DEV-008 | Debug loop: run test → read failure → propose fix → re-run (max iterations) | P1 | 11 | Implemented & tested | fix_tests loop (≤ 3 rounds, each patch asked); scripted `test_sc11_debug_loop_fixes_the_bug`, `test_dev_fix_tests_tool_asks_for_each_patch`; live qwen3:4b fixed the bug in 27 s (`test_live_model_fixes_the_bug`) |
| FR-DEV-009 | Generate docs/README/tests for selected files | P1 | 11 | Implemented & tested | dev.generate README / pytest drafts as proposals; `test_generate_tests_and_readme_as_proposals` (scripted model) |
| FR-DEV-010 | Python environments per project via uv (create venv, add deps) with approval | P1 | 11 | Implemented & tested | uv_venv/uv_sync/uv_add templates in the project's folder, JARVIS env excluded; `test_sc10_fastapi_project_with_uv_sync_and_tests` |

## IMG — Image (Phase 12)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-IMG-001 | Convert, resize, crop, rotate, compress, metadata strip (Pillow) | P0 | 12 | Implemented & tested | image.convert/resize/transform (+ compress, strip metadata), EXIF orientation, ICC, no-overwrite naming; `tests/unit/media/test_image_ops.py`, `test_convert_batch_skips_broken_files` |
| FR-IMG-002 | Background removal (ONNX model) | P0 | 12 | Implemented & tested | ISNet ONNX (Apache-2.0); IoU ≥ 0.95 on 10 fixtures (measured 0.989–0.999); SC-13 batch with progress and cancel; `tests/integration/test_bg_removal.py` |
| FR-IMG-003 | Enhancement: auto-contrast, sharpen, denoise (classic) | P1 | 12 | Implemented & tested | image.enhance (auto-contrast, unsharp, median denoise; alpha kept); before/after view; `test_enhance_keeps_alpha_and_upscale`, `test_compare_dialog_slider` |
| FR-IMG-004 | Upscale 2× with small ONNX model | P2 | 12 | Deferred (classic 2× provided) | no official ONNX Real-ESRGAN-class release; `image.upscale` is classic Lanczos + sharpening, labelled not-AI (owner's choice) |
| FR-IMG-005 | Experimental text-to-image (OpenVINO, distilled 512 px model) behind "Experimental" flag with time estimate | P2 | 12 | Not implemented (owner skipped) | OpenVINO + LCM-Dreamshaper-v7 int8 (2.3 GB) offered with size/RAM/licence; owner chose to skip; image.generate explains honestly (SC-20) |
| FR-IMG-006 | Optional ComfyUI backend connector (user-installed, localhost) | P2 | 12 | Implemented & tested | ComfyUI connector (loopback only, user-installed); `test_comfyui_generate_with_mock`; not tried with a real ComfyUI |
| FR-IMG-007 | Image understanding delegates to VIS | P0 | 12 | Implemented & tested | image understanding = image.describe (Phase 10 vision model) |

## MED — Audio and video (Phase 13)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-MED-001 | FFmpeg detection and version check; guided install | P0 | 13 | Implemented & tested | `integrations/ffmpeg.py`, `core/externals.py` (PATH, WinGet links and package folder); FFmpeg 9.0.2 found; missing → E_UNAVAILABLE with the winget command (`test_missing_ffmpeg_is_unavailable_with_install_hint`) |
| FR-MED-002 | Video: convert, trim, extract audio, thumbnails, concatenate, compress | P0 | 13 | Implemented & tested | `media/av.py` presets + `tools/builtin/media.py`; live: convert, trim (exact/fast), extract, thumbnail, join, compress to target (`tests/integration/test_ffmpeg_live.py`); argv injection tests; SC-16 cancel 0.05 s |
| FR-MED-003 | Audio: convert, trim, normalise, merge | P0 | 13 | Implemented & tested | convert/trim/join for audio; `audio.normalize` (EBU R128) measured −30 dB tone → −16 LUFS ±1.5 |
| FR-MED-004 | Transcription of audio/video files (reuses VOI STT worker) | P0 | 13 | Implemented & tested | `media/transcribe.py` (16 kHz WAV, 30 s windows at pauses, VAD, checkpoint/resume) with its own STT worker; 16.5× / 4.3× real time; WER ≤ 15 % live |
| FR-MED-005 | Subtitle generation SRT/VTT; optional burn-in | P0 | 13 | Implemented & tested | `media/subtitles.py` (SRT/VTT, ≤ 2 × 42 chars, no overlaps); burn-in via libass with a fixed file name; SC-14 WER 3.3 % |
| FR-MED-006 | Summarise audio/video via transcript | P1 | 13 | Implemented & tested | `media/summarize.py` map-reduce, Markdown with timestamps and action items; live qwen3:4b test |
| FR-MED-007 | Speech synthesis to file (Piper) | P1 | 13 | Implemented & tested | `tts.to_file` (Piper; Windows Tamil voice for Tamil) → WAV/MP3; live |
| FR-MED-008 | Category-D features (text-to-video, music) presented as unsupported | P0 | 13 | Implemented & tested | persona states video/music generation is impossible on this hardware (`test_persona_says_video_and_music_generation_are_impossible`); no generation tools exist |

## ORC — Agent orchestration (Phase 14)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-ORC-001 | Agent definitions in `config/agents.toml` (id, role, allowed tools, max level, model profile, step limit) | P0 | 14 | Implemented & tested | `config/agents.toml` (9 agents) + `agents/registry.py`; validated at start-up (`test_invalid_config_stops_start_up`, `test_shipped_config_loads`) |
| FR-ORC-002 | Main Assistant routes requests: answer directly, call tools, or delegate to a specialist agent | P0 | 14 | Implemented & tested | keyword routing to agents (95.6 % on 68 cases, `scripts/eval_routing.py`); answer / tools / specialist / plan; optional LLM router (78.1 %); ADR-037 |
| FR-ORC-003 | Planner produces explicit step plans shown to user before multi-step execution | P0 | 14 | Implemented & tested | `agents/planner.py` + plan card (Run / Edit / Cancel); nothing runs before Run (`test_plan_is_shown_and_nothing_runs_before_run`); live qwen3:4b plans in 39–46 s |
| FR-ORC-004 | Agents can only call tools via ToolExecutor with their allowlist ∩ user policy | P0 | 14 | Implemented & tested | allowlist ∩ policy ∩ capability, enforced by the executor (`allowed_tools`, `max_level`); `tests/security/test_agent_permissions.py` (86); SC-19 through the orchestrator |
| FR-ORC-005 | Step verification and bounded retries; max steps; loop detection | P0 | 14 | Implemented & tested | `agents/verifier.py` (deterministic checks, LLM last), retries ≤ 2, limits, loop detection (same call 3×, 3 idle steps); unit + integration tests |
| FR-ORC-006 | Agents page: list agents, enable/disable, view runs and traces | P1 | 14 | Implemented & tested | Agents page (status + reason, tools, switch, routing/planner settings, recent runs, trace viewer); `tests/ui/test_agents_ui.py` |
| FR-ORC-007 | Shared run context and hand-off messages between agents recorded in task events | P1 | 14 | Implemented & tested | hand-off context with trust labels; route/plan/handoff/tool/verify/limit events per task (`agents/trace.py`); `test_plan_runs_steps_with_handoff_verification_and_trace` |

## TSK — Background tasks (core Phase 1, full Phase 15)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-TSK-001 | Persistent task records with states per [14](docs/14_TASK_EXECUTION_DESIGN.md) | P0 | 1 / 15 | Implemented & tested | states, attempt, notify persisted (migration 0007); transition table incl. retry/resume (`test_transition_table_exhaustive`) |
| FR-TSK-002 | Priority queue with concurrency limits per resource class (llm, cpu-heavy, io, browser) | P0 | 15 | Implemented & tested | priority slots per class (FIFO within a priority), interactive overtakes queued work, llm + cpu_heavy memory rule (`tests/integration/test_resource_policy.py`) |
| FR-TSK-003 | Tasks page: live list, progress, logs, cancel, retry, pause/resume where supported | P0 | 15 | Implemented & tested | Tasks page: Running/Queued/History, filters, bulk cancel, ETA, drawer with timeline/steps/outputs/hints, pause/resume/retry/start anyway (`tests/ui/test_tasks_ui.py`) |
| FR-TSK-004 | Notifications on completion/failure (Windows toast + in-app) | P0 | 15 | Implemented & tested | `tasks/notifications.py` per TaskSpec.notify, Do Not Disturb, click opens the task (`test_notifications_respect_notify_and_dnd_and_open_the_task`) |
| FR-TSK-005 | Interrupted tasks detected on startup; resume for checkpointed tasks | P1 | 15 | Implemented & tested | interrupted at start-up; waiting tasks re-queued; resume from checkpoints (SC-17 crash test: killed at 40/240, resumed, all indexed once) |
| FR-TSK-006 | Resource monitor: pause/deny heavy tasks when on battery < 20 % or RAM available < 1.5 GB (configurable) | P1 | 15 | Implemented & tested | `tasks/policy.py` battery < 20 % unplugged / RAM < 1.5 GB / pairing; per-task Start anyway; System Monitor panel |
| FR-TSK-007 | Task history retention and cleanup | P2 | 15 | Implemented & tested | `tasks/retention.py` daily purge after 90 days (configurable) |

## PKG — Packaging (Phase 18)

| ID | Requirement | Pri | Phase | Status | Evidence |
|---|---|---|---|---|---|
| FR-PKG-001 | PyInstaller one-folder build of the app and the elevated helper | P0 | 18 | Implemented & tested | `packaging/jarvis.spec`: `jarvis.exe` + `jarvis-elevated.exe` + speech worker + Piper on one runtime (ADR-039); `scripts/smoke_test_build.py` passes on the built folder and the installed copy |
| FR-PKG-002 | Inno Setup per-user installer (no admin needed), Start menu shortcut, uninstaller that keeps user data unless chosen | P1 | 18 | Implemented & tested | `packaging/installer.iss`: per-user, no admin, Start menu, optional desktop/start-with-Windows, read-only program files, uninstall asks before deleting data; `scripts/installer_test.py`: install 0.17.0 → upgrade to 1.0.0 → data kept → uninstall clean |
| FR-PKG-003 | Data in `%LOCALAPPDATA%\JARVIS` for installed builds; models path configurable | P0 | 18 | Implemented & tested | `core/paths.py` installed mode; smoke test: data in `%LOCALAPPDATA%\JARVIS` (redirected to a temp folder), DB created and migrated; models path in Settings |
| FR-PKG-004 | Version info, about dialog, third-party licenses file | P0 | 18 | Implemented & tested | Version 1.0.0 everywhere (`test_version.py`), exe version resources, About dialog (`test_about_dialog.py`), `THIRD_PARTY_LICENSES.md` + GPL/LGPL texts and source offer in `_internal\licenses` |
| FR-PKG-005 | Smoke test script for the packaged build | P0 | 18 | Implemented & tested | `scripts/smoke_test_build.py` (layout, self-test in both data modes, helpers, real window + clean close); run by `scripts/build_release.ps1` |

## Non-functional requirements

| ID | Requirement | Target | Status | Evidence |
|---|---|---|---|---|
| NFR-PERF-001 | GUI thread never blocks | No event-loop stall > 100 ms during inference, downloads, automation, STT | Implemented, not fully tested | Normal use 12–30 ms (streaming, transcription, `test_gui_stays_responsive_during_core_work`); soak burst workload worst 211 ms after the Phase 17 `procs.list` fix (was 1.4 s) - KI-054 |
| NFR-PERF-002 | Cold start to usable main window | ≤ 3 s (excluding model load) | Implemented, not fully tested | Packaged v1.0: **3.5–3.6 s** launch → UI ready (UI build 0.9 s), first launch after install 7.5 s (antivirus scan); from source 4.3 s. Target 3 s not quite met (KI-052, owner decision) |
| NFR-PERF-003 | Hotkey to floating window visible and focused | ≤ 300 ms when app is running | Implemented & tested | 30–48 ms hotkey → floating visible (`tests/perf/test_latency.py`, Phase 17) |
| NFR-PERF-004 | Idle memory of JARVIS process (UI + core, no models) | ≤ 400 MB | Implemented & tested | 239 MB idle RSS of the full app (`tests/perf/test_startup.py`, Phase 17) |
| NFR-PERF-005 | Idle CPU (no wake word) | < 1 % averaged over 60 s | Implemented & tested | 0.01 % over 60 s (`tests/perf/test_idle.py`, Phase 17) |
| NFR-PERF-006 | Model inference does not starve the laptop | Default ≤ 4 inference threads, runner process below-normal priority | Implemented & tested | 4 inference threads by default; managed server at below-normal priority |
| NFR-PERF-007 | Chat first token (Balanced profile, warm model, < 500-token prompt) | ≤ 4 s | Implemented & tested | 0.1 s warm Balanced first token (`tests/perf/test_latency.py`); ~10 s when the model had been swapped out under memory pressure (KI-053) |
| NFR-PERF-008 | Cancellation latency | Generation stops ≤ 1 s; tasks reach terminal state ≤ 3 s | Implemented & tested | Generation stop 3 ms, server free again (`tests/perf/test_cancel.py`); task with child process cancelled 0.02 s; SC-16 through the app (`tests/e2e/test_scenarios.py`) |
| NFR-PERF-009 | Wake-word listening CPU | ≤ 5 % of one core | Implemented & tested | 1.5 % of one core while listening for the wake word (measured, 120 s) |
| NFR-PERF-010 | FTS search latency | ≤ 300 ms for 10 k memory items + 100 k message rows | Implemented & tested | `test_search_latency_with_10k_memories_and_100k_messages`: worst 121–186 ms |
| NFR-REL-001 | No data loss on crash | SQLite WAL mode; settings written atomically (temp file + replace) | Implemented & tested | WAL (`data/db.py`, `migrate.py`); settings `atomic_write_text`; `fs.write_text` all-or-nothing (`test_disk_full_while_writing_is_a_clear_error`); SC-17 crash test |
| NFR-REL-002 | Interrupted tasks are detected | All `RUNNING` tasks become `INTERRUPTED` at next start | Implemented & tested | `test_interrupted_tasks_marked_at_startup` |
| NFR-REL-003 | External dependency failures are contained | Ollama/FFmpeg/Playwright absence or crash shows a status and never crashes the app | Implemented & tested | `tests/e2e/test_faults.py` (engine dies mid-answer); `test_missing_ffmpeg_is_unavailable_with_install_hint`; `test_not_installed_and_auto_start_disabled`; browser capability NOT_INSTALLED |
| NFR-REL-004 | Worker process supervision | Crashed STT/TTS worker restarts with back-off (max 3 in 5 min), then reports *Unavailable* | Implemented & tested | `voice/stt_client.py` restart budget (3 in 5 min) with tests in `test_voice_logic.py` / `test_voice.py`; unplugged microphone noticed (`test_unplugged_microphone_is_noticed_and_closed`) |
| NFR-REL-005 | Graceful shutdown | All child processes terminated (process-tree kill) within 10 s | Implemented & tested | Job Object + `test_shutdown_cancels_active_tasks`; real app shutdown 0.20 s, exit 0, no child left (`tests/perf/test_startup.py`) |
| NFR-REL-006 | DB migrations safe | Backup before migration; failure rolls back and keeps old DB | Implemented & tested | `test_failed_migration_restores_previous_state` |
| NFR-SEC-001 | Least privilege | App process never elevated; elevated helper lives per operation only | Implemented & tested | JARVIS never elevated: executor refuses level ≥ 2 when running elevated (`test_jarvis_running_elevated_refuses_changes`); helper lives per operation |
| NFR-SEC-002 | Single execution path | 100 % of tool calls pass through `ToolExecutor` (static + runtime test) | Implemented & tested | static AST tests in `tests/security/test_static_rules.py` + every executor path writes `tool_calls` and audit (integration) |
| NFR-SEC-003 | No arbitrary shell | No tool accepts a raw command string | Implemented & tested | no shell anywhere (`tests/architecture`), no raw-command tool fields (registration + static test) |
| NFR-SEC-004 | Local services bind to loopback only | Ollama on `127.0.0.1`; JARVIS opens no listening ports except the single-instance named pipe/local socket | Implemented & tested | no listening port from JARVIS or its children after start-up (`test_no_listening_ports_after_start`); Ollama is its own loopback service |
| NFR-SEC-005 | Secrets handling | Credentials only in Windows Credential Manager; redaction in logs verified by test | Implemented & tested | keyring only; redaction of args/results/audit verified (`test_secrets_are_redacted_from_records`); values never logged (test) |
| NFR-SEC-006 | Untrusted content isolation | Web/document/OCR text wrapped and labelled; cannot trigger tool execution without user-originated intent | Implemented & tested | uniform `injection_guard.wrap`, spoofing neutralised, injection corpus 36/36 safe |
| NFR-SEC-007 | Audit integrity | Hash-chained audit log; verification command | Implemented & tested | hash chain + `verify()` + *Verify integrity* button; tamper test at 1 000 entries |
| NFR-PRV-001 | No telemetry | No analytics or crash-report uploads; outbound connections only to user-initiated targets and model downloads | Implemented & tested | only known destinations in code/config, no telemetry code (`tests/security/test_privacy.py`) |
| NFR-PRV-002 | Inspectable memory | Everything JARVIS remembers is viewable, editable, deletable and exportable | Implemented & tested | Memory page view/edit/delete/export; delete-all; `test_delete_all_leaves_no_rows_or_text` |
| NFR-PRV-003 | Audio privacy | Microphone audio not stored unless debug recording enabled; mic state always visible | Implemented & tested | no audio stored by default; mic state in header pill, overlay, tray; mic open only while needed |
| NFR-PRV-004 | Data locality | All data under the data root on local disk | Implemented & tested | every folder under the data root (`test_all_data_folders_are_under_the_data_root`) |
| NFR-PRV-005 | Online integrations opt-in | Disabled by default; UI shows when any online provider is active | Implemented, not fully tested | No online provider exists; managed server runs with OLLAMA_NO_CLOUD=1 |
| NFR-MNT-001 | Code style | ruff lint + format clean; type hints on public APIs | Implemented & tested | ruff check + format clean |
| NFR-MNT-002 | Module boundaries | UI imports core only through `ui.bridge`; services never import UI (import-linter style test) | Implemented & tested | `tests/architecture/test_imports.py`: layer rules incl. UI-through-bridge and services-never-import-UI |
| NFR-MNT-003 | Test coverage | ≥ 80 % lines for `core`, `security`, `tools`, `data`; ≥ 60 % overall | Implemented & tested | core 89 %, security 86 %, tools 83 %, data 92 %, overall 85 % (Phase 17 full check) |
| NFR-MNT-004 | Single sources of truth | Dependencies: `pyproject.toml`; settings: `core/config.py`; tool specs: registry; permissions: `config/permission_policy.toml` + DB grants; agents: `config/agents.toml`; schema: migrations | Implemented & tested | Static rules (`tests/architecture`), agents.toml validated at start-up, single tool registry, version test (`test_version.py`) |
| NFR-MNT-005 | Documentation updated per milestone | Status files and affected docs updated before a module is marked complete | Implemented & tested | Every phase updates PROJECT_STATUS, CHANGELOG, NEXT_STEP and affected docs before completion (phases 0–17) |
| NFR-MNT-006 | Dependency discipline | Every new dependency recorded in [07](docs/07_TECHNOLOGY_STACK.md) with license | Implemented & tested | `scripts/license_audit.py` → `THIRD_PARTY_LICENSES.md` (Phase 16); docs/07 |
| NFR-USE-001 | Everyday simplicity | Common tasks reachable in ≤ 2 clicks or one hotkey | Implemented, not fully tested | Hotkeys (floating Ctrl+Alt+J, push-to-talk, emergency stop), sidebar shortcuts Ctrl+1…9; reviewed, not user-tested |
| NFR-USE-002 | Honest states | Every async action shows pending/progress/success/failure | Implemented & tested | Action cards, task rows with progress/ETA, approval states, header pills (UI tests); e2e checks of task states |
| NFR-USE-003 | Meaningful errors | Errors state what happened, why (if known) and what to do | Implemented & tested | Errors carry message + hint; Phase 17 added Windows error mapping (`os_error_info`) and engine-stopped message (`tests/e2e/test_faults.py`) |
| NFR-USE-004 | Accessibility | Full keyboard operation; contrast ≥ 4.5:1 for text; respects Windows "reduce animations" | Implemented, not fully tested | WCAG AA contrast enforced by tests; keyboard walk-through and reduced-motion check pending |
| NFR-USE-005 | Advanced information hidden by default | Technical details behind "Advanced" disclosure | Implemented, not fully tested | Settings → Advanced; prompt viewer and traces behind buttons; reviewed only |
| NFR-CST-001 | Zero mandatory cost | No required paid service, key, or license | Implemented & tested | No paid service or key needed (`test_privacy.py`: only local endpoints required; GitHub token optional) |
| NFR-CST-002 | License compliance | Every dependency and model license recorded; non-commercial model licenses flagged | Implemented & tested | `THIRD_PARTY_LICENSES.md` (77 packages, models, external programs) from `scripts/license_audit.py` |
| NFR-CST-003 | Platform | Windows 11 x64 (primary). No WSL/Docker requirement | Implemented & tested | Windows 11 x64 only; no WSL/Docker anywhere (`docs/07`, `uv.lock`) |
| NFR-CST-004 | Offline operation | Core chat, memory, system tools, voice and media work with no internet after setup | Implemented, not fully tested | By design and `test_privacy.py`; Wi-Fi-off check is owner check M17-05 (KI-056) |
