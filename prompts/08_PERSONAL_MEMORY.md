# Phase 8 — Personal Memory

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Give JARVIS inspectable, user-controlled long-term memory: preferences, instructions, facts, notes and projects with full CRUD; assistant-suggested memories that require acceptance; SQLite FTS5 search across memories, conversations and indexed documents; relevant-memory injection into prompts with attribution; document indexing of chosen folders; export and delete-all. Semantic search only behind the ADR-009 gate.

## 2. Documentation to read
`docs/09` M08, `10` (memory, projects, documents, FTS, embeddings), `12` §2 (memory tools), `13` (Memory page), `19` ADR-008/009, `02` SC-08, checklist MEM.

## 3. Preconditions
- [ ] Phases 1–7 *Completed* (minimum Phase 5 for tools; Phase 6 loop for chat use); tests pass.

## 4. Dependencies
`python-docx` (MIT). `pypdf` already present. No vector DB. (`sqlite-vec` only after ADR-009 evaluation and owner approval.)

## 5. Files
```
src/jarvis/contracts/memory.py
src/jarvis/memory/{service,retrieval,indexer,extractors,suggestions,export}.py
src/jarvis/tools/builtin/memory.py
src/jarvis/data/migrations/0005_memory.sql   (projects, memories, memory_suggestions, documents, document_chunks, FTS tables + triggers, conversations.project_id, workspaces.project_id)
src/jarvis/data/repos/{memories,projects,documents}.py
src/jarvis/ui/pages/{memory,projects}.py, ui/components/{memory_item,suggestion_card}.py
scripts/eval_memory_search.py               (ADR-009 evaluation harness)
tests/unit/memory/*, tests/integration/test_memory_*.py, tests/perf/test_fts_latency.py
```

## 6. Depends on
Phase 4 (ContextBuilder hook for instructions & memories), Phase 5 (tools/policy), Phase 1 (tasks for indexing).

## 7. Interfaces
`MemoryService`, `DocumentIndexer` per `docs/09` M08; tools `memory.search` L1, `memory.add/update` L2, `memory.delete` L2 destructive.

## 8. Implementation requirements
1. CRUD with validation (title ≤ 120 chars, content ≤ 8 KB); pinned items always considered for prompts.
2. Suggestions: when the model's turn includes a `memory_suggestion` (structured field) or the user says "remember…", create a suggestion card in chat → Accept/Edit/Reject; nothing saved silently (FR-MEM-003). Explicit "remember X" from the user may save directly after showing the saved item (user-originated).
3. Retrieval: FTS5 bm25 with query sanitisation (escape FTS syntax), kind filters, recency boost; `relevant_for_prompt` selects ≤ N items within token budget; instructions & preferences injected in system prompt section "User instructions" with memory IDs; prompt viewer shows them.
4. Projects page: create project, link root folder (offers to add as authorised workspace via Permissions flow), notes, linked conversations.
5. Document indexing: user selects folders (must be authorised); extract txt/md/code/pdf/docx; chunk ~1 200 chars with overlap 150; sha256 + mtime change detection; background task, pausable & resumable (checkpoint = last path); skip files > 20 MB and binaries; progress UI.
6. Unified search page: memories, conversations, documents with source links (open conversation/file).
7. Export: JSON (machine) + Markdown (human) to chosen folder; delete-all: confirmation with counts, hard delete incl. FTS rows, then `VACUUM`.
8. ADR-009 gate: implement `scripts/eval_memory_search.py` that runs a query set (owner-provided or built from real data with owner consent) and reports FTS recall@5; semantic search is **not** implemented unless the result and owner approval justify it; record outcome in ADR-009.

## 9. UI/UX
Memory page: tabs Memories · Suggestions · Documents · Search; filters by kind; inline edit; empty states explaining how memory works and that it is local and deletable.

## 10. Security & privacy
Memory never sent to web forms/domains without explicit approval (EXTERNAL_COMMUNICATION); document indexing respects PathGuard (no denylisted paths, `.env` skipped); content treated as untrusted when injected (except user-authored memories, which are trusted instructions but still cannot override the permission system).

## 11. Error handling
Corrupt/encrypted PDF; unreadable file (permission); FTS query syntax errors (sanitised); DB size growth warning (> 1 GB).

## 12. Async
Indexing as `io`/`cpu_heavy` mixed task (extraction in `to_thread`, chunked); search < 300 ms; UI responsive during indexing of 5 000 files.

## 13. Unit tests
FTS sanitiser; chunker; change detection; prompt budget selection; suggestion lifecycle; export format.

## 14. Integration tests
SC-08 end-to-end with scripted LLM; indexing fixture folder (txt/md/pdf/docx); resume after interruption; delete-all leaves no rows (incl. FTS shadow tables); perf test NFR-PERF-010 with seeded 10 k memories / 100 k messages.

## 15. Acceptance criteria
FR-MEM-001…007 with evidence; FR-MEM-008 status recorded per ADR-009; NFR-PRV-002 satisfied.

## 16. Documentation
`docs/10` final SQL, ADR-009 result, status files, checklist, `NEXT_STEP.md` → Phase 9.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
