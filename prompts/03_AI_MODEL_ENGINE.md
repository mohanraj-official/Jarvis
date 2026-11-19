# Phase 3 — Local AI Model Engine

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Implement the `LLMProvider` abstraction, the Ollama provider and runtime manager, model profiles, the curated model catalog, the Model Manager page (download with progress/cancel, delete, set profile, benchmark), the resource guard, and real benchmarks on this laptop. Update the feasibility assessment with measured numbers. Then select (with the owner) the default Balanced model.

## 2. Documentation to read
`docs/05`, `06`, `07` §3, `09` M03, `10` (models table), `11` §5 (model events), `13` §4.6, `14` (download tasks), `19` ADR-006, checklist BRN.

## 3. Preconditions
- [ ] Phases 1–2 *Completed*; tests pass now.
- [ ] Ollama installed by the owner (`winget install --id Ollama.Ollama -e`) — if not, implement everything that does not need it, show the honest "Ollama not installed" state with install instructions, and mark live tests skipped.
- [ ] Re-run `scripts/audit_environment.py`; confirm available RAM ≥ 4 GB before downloading a model.
- [ ] Before any model download: show the owner name, size, RAM need, license; get approval. One download at a time.

## 4. Dependencies
`httpx` (BSD-3). Optional (experimental, only if benchmarking NPU path is approved): `openvino`, `openvino-genai` in extra `imagegen`/`npu` — do **not** install unless the owner approves.

## 5. Files
```
src/jarvis/contracts/llm.py                 (ChatMessage, ChatRequest, ChatChunk, ChatResponse, ModelInfo, PullProgress, ProviderHealth, BenchmarkResult)
src/jarvis/brain/providers/{base,ollama,fake}.py
src/jarvis/integrations/ollama_runtime.py   (detect/start/stop/health of `ollama serve`)
src/jarvis/brain/{model_manager,catalog,structured,tokens}.py
config/model_catalog.toml                   (verified entries: id, ollama tag, profile, params, quant, size_bytes, ram_mb, license, license_url, notes, fit)
src/jarvis/data/migrations/0002_models.sql
src/jarvis/ui/pages/models.py, ui/components/model_card.py
scripts/benchmark_models.py, scripts/eval_routing.py (stub prompt set used again in Ph14)
tests/contract/test_provider.py, tests/unit/brain/*, tests/integration/test_ollama_live.py
```

## 6. Depends on
Phase 1 (TaskManager, ProcessSupervisor, externals, DB), Phase 2 (pages, bridge, header model pill).

## 7. Interfaces
`LLMProvider`, `ModelManager` exactly per `docs/09` M03. Events `model.status`, `model.download.progress`.

## 8. Implementation requirements
1. Ollama HTTP client to `http://127.0.0.1:11434` only; endpoints: `/api/version`, `/api/tags`, `/api/ps`, `/api/chat` (stream), `/api/pull` (stream), `/api/delete`, `/api/embed`, `/api/show`.
2. Runtime manager: states `not_installed | stopped | starting | running | error`; if `manage_ollama` setting true and stopped, start `ollama serve` via ProcessSupervisor with env `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_MODELS=<models>/ollama`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`, below-normal priority; never kill an Ollama instance JARVIS did not start.
3. Catalog: verify each candidate's tag, size and license **at implementation time** from the Ollama library page/model card (record date); include at least one Fast, two Balanced candidates (prefer Apache-2.0/MIT), one Quality, one Vision; mark fit by RAM rule (`ram_mb ≤ available budget`).
4. Profiles in settings map profile → model tag; `ensure_ready()` enforces single heavy model, `keep_alive` (default "10m"), `num_thread` (default 4), `num_ctx` (default 4096 Balanced).
5. Streaming with cancellation: closing the httpx stream aborts generation; verify via `/api/ps` behaviour.
6. Structured output: pass JSON schema via `format`; validate with pydantic; one repair retry with error feedback; then `E_VALIDATION`.
7. Tool calling: use native `tools` when model supports it (from `/api/show` capabilities), else JSON fallback using the `Decision` schema subset.
8. Token estimation: use `prompt_eval_count`/`eval_count` from responses for accounting; heuristic chars/3.5 for budgeting before calls.
9. Downloads: disk-space check (size × 1.2) before start; one at a time (queue); progress from pull stream; cancel aborts stream (partial blobs remain for resume; document); verify by `/api/tags` after completion; record in `models` table.
10. Benchmark: fixed prompts (short Q&A, 300-token summary, JSON decision); measure load time, first-token latency, tokens/s, peak RSS of ollama runner (psutil); store in `models.benchmark_json`; show in UI.
11. Experimental: benchmark Ollama with `OLLAMA_IGPU_ENABLE=1`/Vulkan (only if the installed Ollama version documents it) vs CPU; record outcome even if slower. NPU/OpenVINO only with owner approval.
12. Header pill shows real state: runtime status, active profile, loaded model.

## 9. UI/UX
Models page per `docs/13` §4.6; download cards with cancel; license chip; "Too large for this laptop" badge disables download unless owner overrides with a confirmation explaining risk.

## 10. Security
Loopback only; no remote hosts; downloads only via Ollama; record model license; no model files executed.

## 11. Error handling
Ollama not installed/not running/crashed; port in use by something else (report); OOM/`500` from runner → suggest Fast profile; pull network errors (retryable); disk full; model not found.

## 12. Async
All HTTP in core loop; streaming parsing incremental; UI receives throttled token batches (≤ 30 Hz) — measure UI responsiveness during a 1 000-token generation.

## 13. Unit tests
catalog validation; profile resolution; structured output repair path (FakeProvider); token budgeting; single-heavy-model rule; download queue (one at a time, disk check).

## 14. Integration tests
`live_ollama`: health, list, stream with cancel (< 1 s), structured output, tool call, embed (if embedding model present), benchmark run. Provider contract suite runs against FakeProvider and Ollama.

## 15. Acceptance criteria
FR-BRN-001…012 with evidence (FR-BRN-013 interface only); first-token latency and tokens/s measured and written into `docs/06` (replacing estimates) and `docs/05`; default Balanced model chosen with the owner and recorded.

## 16. Documentation
`docs/06` measured numbers, `docs/07` model table updated, `docs/16` Ollama steps verified, `docs/18` if new limitations, ADR for final model choice, status files.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
