# Phase 4 — Chat and Conversation

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Make JARVIS a genuinely useful local chat assistant: streaming conversations in the main and floating windows, persistence, search, stop/regenerate/edit, context-window management, attachments (text, code, PDF; images routed later to Vision), system-prompt assembly, and honest error handling. **No tool execution yet** (that arrives in Phases 5–6).

## 2. Documentation to read
`docs/09` M04, `10` (conversations/messages), `11` §5, `13` §4.2–4.3, §6, `12` §6 (untrusted content applies to attachments), checklist CHT.

## 3. Preconditions
- [ ] Phases 1–3 *Completed*; tests pass; a Balanced model installed and benchmarked (or record that live tests are skipped).

## 4. Dependencies
`pypdf` (BSD-3) for PDF text. Nothing else.

## 5. Files
```
src/jarvis/contracts/chat.py
src/jarvis/chat/{service,context,prompting,attachments,titles}.py
src/jarvis/chat/prompts/persona.md         (JARVIS persona: concise, honest about uncertainty and capabilities)
src/jarvis/data/migrations/0003_conversations.sql
src/jarvis/data/repos/conversations.py
src/jarvis/ui/pages/assistant.py (complete), ui/floating.py (enable chat), ui/components/{message_view,conversation_list,composer,code_block}.py
tests/unit/chat/*, tests/integration/test_chat_*.py, tests/ui/test_chat_ui.py
```
Also add `tasks.conversation_id` column in 0003 (see `docs/10` §4).

## 6. Depends on
Phase 3 provider + ModelManager; Phase 1 TaskManager (each turn = `chat.turn` task, resource class `llm`, priority 80); Phase 2 UI.

## 7. Interfaces
`ConversationService`, `ContextBuilder` per `docs/09` M04; events `chat.*` per `docs/11` §5.

## 8. Implementation requirements
1. Send flow per `docs/08` §6.1; assistant message row created with `status=streaming`, updated on completion/cancel/error.
2. Streaming render: append tokens in batches (≤ 30 Hz); Markdown rendered incrementally (re-render last block only); code blocks with language label and Copy.
3. Stop (`Ctrl+.` and button) → cancels task → partial message saved `cancelled`.
4. Regenerate last answer; edit last user message and resend (previous answer kept as superseded in metadata).
5. ContextBuilder: persona + user instructions placeholder (filled by MEM in Ph8) + rolling history within `num_ctx` budget reserving 25 % for the answer; when over budget, summarise oldest turns into a cached summary message (background `llm` task, low priority).
6. Auto-title after first exchange using the Fast profile if installed (else first 6 words).
7. Conversation list: new, rename, archive, delete (confirm), search via `messages_fts` and title.
8. Attachments: text/code ≤ 1 MB, PDF ≤ 200 pages (pypdf text; warn when no text layer); included as `UntrustedContent` blocks with file name; images show "Image understanding arrives with Vision (Phase 10)".
9. "Advanced → View prompt" shows the exact messages sent (for transparency).
10. Errors: provider unavailable → inline error card with Retry / Open Models; timeout → retry.
11. Floating window uses the same service; `Ctrl+Enter` expands to main window on the same conversation.
12. Export conversation to Markdown (P2; implement if time allows, else record deferral).

## 9. UI/UX
`docs/13` §4.2–4.3: empty state with 4 example prompts that work now; Stop replaces Send while generating; profile selector in composer reflects real model; long histories virtualised/lazy-loaded (50 messages per page).

## 10. Security
Attachments are untrusted content (labelled in prompt); no file paths outside user-chosen files are read; message contents not logged at INFO.

## 11. Error handling
Model not loaded (auto-load with status "Loading model…"); OOM; stream interrupted; DB write failure (message kept in memory, banner); PDF encrypted/unreadable.

## 12. Async
Each turn is a task; UI stall test during a long generation with simultaneous scrolling; cancel latency < 1 s measured.

## 13. Unit tests
context budgeting/truncation/summary trigger; prompt assembly order; attachment size limits; title generation fallback; FTS triggers.

## 14. Integration tests
FakeProvider end-to-end send/stream/stop/regenerate/edit; persistence across restart; search; live_ollama smoke chat; PDF attachment with fixture.

## 15. Acceptance criteria
FR-CHT-001…008 (009 P2) with evidence; SC-01 passes (manual + timing); NFR-PERF-007 measured.

## 16. Documentation
`docs/10` (final SQL), `docs/13` tweaks, status files, checklist, `NEXT_STEP.md` → Phase 5.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
