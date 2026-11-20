# 19 — Architecture Decision Records

Format: context · decision · consequences · status. Changing an *Accepted* decision requires a new ADR that supersedes it **and the owner's approval** (master prompt §6, §17).

| ADR | Title | Status |
|---|---|---|
| 001 | Single-process Python desktop app on PySide6 | Accepted |
| 002 | Concurrency: Qt GUI thread + one asyncio core thread + supervised processes | Accepted |
| 003 | Python 3.13 as project interpreter | Accepted |
| 004 | uv for Python, venv and lockfile | Accepted |
| 005 | No HTTP API layer (no FastAPI) | Accepted |
| 006 | Ollama behind an `LLMProvider` abstraction; OpenVINO experimental | Accepted |
| 007 | Custom lightweight orchestrator instead of LangGraph | Accepted |
| 008 | SQLite + FTS5 via aiosqlite with forward-only SQL migrations | Accepted |
| 009 | No vector database until a measured need | Accepted |
| 010 | Windows UI Automation (pywinauto) over coordinate automation | Accepted |
| 011 | Per-operation UAC-elevated helper with compiled allowlist | Accepted |
| 012 | Phase-order adjustments (task core + DB in Phase 1) | Accepted (owner approval 2026-11-18) |
| 013 | Global hotkey via Win32 `RegisterHotKey` | Accepted |
| 014 | Playwright with installed Edge and an isolated profile | Accepted |
| 015 | Piper TTS as separate process; SAPI fallback | Accepted |
| 016 | Windows built-in OCR as primary OCR | Accepted (verify in Phase 10) |
| 017 | Project root at `M:\Dexter AI\JARVIS` | Accepted |
| 018 | Settings: pydantic schema + TOML file; secrets in Credential Manager | Accepted |
| 019 | Project interpreter stored in `.uv/python` inside the repo | Accepted (Phase 1) |
| 020 | PySide6-Essentials instead of the full PySide6 package | Accepted (Phase 2) |
| 021 | Original token-coloured line icons instead of a bundled icon library | Accepted (Phase 2) |
| 022 | Default models: qwen3:4b-instruct (Balanced) and qwen3:1.7b (Fast) | Accepted (Phase 3, owner-approved) |
| 023 | Use an already-running Ollama (tray app) as external; manage a private server only when none runs | Accepted (Phase 3) |

---

### ADR-001 Single-process Python desktop app on PySide6
**Context:** Need native tray, global hotkey, polished UI, one app, one language, low RAM. **Decision:** Python + PySide6 (Qt 6, LGPL). **Consequences:** + one codebase, native widgets, QSS theming, no Node/Rust toolchain; − Qt Widgets styling needs a disciplined design system; LGPL requires dynamic linking (PyInstaller default satisfies this).

### ADR-002 Concurrency model
**Context:** UI must never freeze (NFR-PERF-001); master prompt forbids ad-hoc mixing of loops/threads/processes. **Decision:** GUI thread runs Qt only. One core thread runs a single asyncio loop that owns all services. Blocking calls use a bounded `to_thread` pool; CPU-heavy or crash-prone work runs in supervised child processes (Ollama, STT worker, FFmpeg, Piper, Edge). Communication: `CoreBridge` (run_coroutine_threadsafe) UI→core; EventBus → Qt signal core→UI. **Rejected:** qasync/QtAsyncio (single loop in GUI thread: any slow coroutine step blocks painting); multiprocessing for everything (complex state sharing). **Consequences:** clear ownership; services are UI-agnostic and testable without Qt; requires discipline that no service touches widgets.

### ADR-003 Python 3.13
**Context:** System has Python 3.15.2 only; onnxruntime 1.32 and openvino 2026.4 publish no cp315 wheels (PyPI check 2026-11-18). **Decision:** Project venv on CPython 3.13 x64. **Consequences:** system Python untouched; revisit when all dependencies support 3.14+.

### ADR-004 uv
**Decision:** uv manages the interpreter, venv, `pyproject.toml` dependency groups and `uv.lock`. **Consequences:** reproducible installs, fast; one extra tool (free). Fallback with pip documented.

### ADR-005 No HTTP API layer
**Context:** Single user, single process; no external client. **Decision:** in-process calls only; no FastAPI. **Consequences:** fewer moving parts, no open ports. Revisit only for an approved browser extension/mobile client.

### ADR-006 Ollama + provider abstraction
**Context:** Need free local inference, model management, tool calling, embeddings, VLMs on Windows. **Decision:** Ollama via its loopback HTTP API behind `LLMProvider`. OpenVINO GenAI provider is an experimental second implementation for NPU/iGPU benchmarking. Ollama iGPU/Vulkan acceleration (opt-in in recent versions) is benchmarked, not assumed. **Consequences:** models swappable via profiles; dependency on an external service process with its own updater.

### ADR-007 Custom orchestrator
**Context:** Small local models; strict permission boundary; few agents. **Decision:** ~1–2 k LOC orchestrator: structured `Decision` output, explicit plans, bounded loops, tool calls only through `ToolExecutor`. **Rejected:** LangGraph/CrewAI/AutoGen (large dependency trees, abstractions that obscure the security boundary, little benefit at this scale). **Consequences:** full control and testability; we maintain the loop logic ourselves.

### ADR-008 SQLite + FTS5
**Decision:** stdlib SQLite (FTS5 verified), aiosqlite single connection, WAL, forward-only numbered SQL migrations with checksums and pre-migration backups. **Rejected:** ORMs/Alembic (unneeded weight), server DBs. **Consequences:** simple, portable single file; raw SQL in repositories, covered by tests.

### ADR-009 No vector DB yet
**Decision:** FTS5 first. Semantic search is added only if an evaluation set (≥ 50 real queries from the owner's data) shows FTS recall is insufficient; then use a local embedding model + `sqlite-vec` or brute-force cosine in the same DB. **Consequences:** less RAM and complexity now.

### ADR-010 UIA over coordinate automation
**Decision:** pywinauto UIA backend and its input functions; PyAutoGUI not included. Coordinate-based fallback may be proposed later for specific apps with its own ADR. **Consequences:** robust for standard apps; some apps unsupported (LIM-11).

### ADR-011 Elevated helper
**Decision:** separate `jarvis-elevated` executable launched via `ShellExecuteW runas` per operation; HMAC-signed, nonce-protected request; compiled allowlist; exits after one operation. JARVIS never runs elevated. **Consequences:** UAC prompt every time (intentional); minimal attack surface.

### ADR-012 Phase-order adjustments (Accepted 2026-11-18)
**Context:** Master prompt orders the background task manager in Phase 15 and memory in Phase 8, but earlier phases need cancellable tasks and persistence. **Decision:** implement task-execution core and DB/migrations in Phase 1; Phase 15 completes the task manager; Phase 8 delivers memory features. Approved by the owner on 2026-11-18 together with the Phase 0 architecture.

### ADR-013 RegisterHotKey
**Decision:** Win32 `RegisterHotKey` via a `QAbstractNativeEventFilter` on the GUI thread. **Rejected:** `keyboard` package (global low-level hook; privacy and admin concerns). **Consequences:** reliable, no hooks; push-to-talk "hold" detection uses `GetAsyncKeyState` polling at 50 Hz while recording only (no global hook).

### ADR-014 Edge via Playwright, isolated profile
**Decision:** `chromium.launch_persistent_context(channel="msedge", user_data_dir=<data>/browser_profile, headless=False)`. Never the user's real profile. **Consequences:** no 150 MB browser download; user signs in to sites inside the JARVIS profile manually when needed.

### ADR-015 Piper as subprocess
**Decision:** Piper (GPL-3.0) runs as a separate process; Windows SAPI is the zero-download fallback; Kokoro evaluated in Phase 9. **Consequences:** license boundary kept clean; small IPC latency.

### ADR-016 Windows OCR — **Accepted (verified in Phase 10, 2026-11-19)**: the WinRT projections install on Python 3.13 and read the fixtures in 13–137 ms; RapidOCR was not needed.
**Decision:** `Windows.Media.Ocr` through WinRT Python projections; RapidOCR as fallback only if needed. Verify package availability for Python 3.13 in Phase 10. **Consequences:** fast, offline, zero model download; language depends on installed Windows language packs.

### ADR-017 Project root
**Decision:** Repository root is `M:\Dexter AI\JARVIS` (workspace folder `M:\Dexter AI` was empty; the master prompt's structure starts at `JARVIS/`). M: has 97 GB free, suitable for models in dev.

### ADR-018 Settings and secrets
**Decision:** pydantic `Settings` schema in `jarvis/core/config.py` is the single source for keys and defaults; user values in `data/settings.toml` written atomically; secrets only in Windows Credential Manager via keyring. **Consequences:** human-readable config; schema migrations via a `version` field and upgrade functions.

### ADR-019 Project interpreter location (Phase 1, 2026-11-18)
**Context:** uv installs managed Pythons under `%APPDATA%\uv\python`. Processes started from the Claude desktop app (an MSIX-packaged app) have writes to `%APPDATA%` redirected into the app's private package storage, so an interpreter installed there by a development session would not exist for the owner's own terminals, and the `.venv` would point at a path they cannot see. **Decision:** install CPython 3.13 with `UV_PYTHON_INSTALL_DIR=<repo>\.uv\python` (gitignored); `.venv` is created from it. **Consequences:** the environment works identically in Claude sessions and normal terminals; ~100 MB in the project folder on M:; anyone recreating the environment sets that variable before `uv python install` (docs/16 §2). The uv cache stays at its default location (it is only a cache).

### ADR-020 PySide6-Essentials (Phase 2, 2026-11-18)
**Context:** `pip/uv add pyside6` installs Essentials + Addons + WebEngine + PDF (~650 MB). JARVIS needs QtCore/Gui/Widgets/Svg only; Markdown is rendered by `QTextDocument` (Essentials). **Decision:** depend on `pyside6-essentials` (~209 MB, LGPL-3.0). **Consequences:** smaller install and package; any future need for an Addons module (e.g. QtMultimedia) requires an explicit decision.

### ADR-021 Own icon set (Phase 2)
**Context:** docs/13 named Lucide; bundling it would add files and a licence notice for a few dozen glyphs. **Decision:** draw ~30 original 24×24 stroke icons in `ui/icons.py`, coloured from tokens at render time (cached per colour). **Consequences:** zero third-party assets; consistent style; adding icons means drawing them.

### ADR-002 addendum (Phase 2)
The core loop thread is now a daemon thread and aiosqlite's worker thread is marked daemon before it starts. Orderly shutdown is unchanged (`CoreRuntime.stop()` runs hooks, cancels tasks, drains the executor and joins); the change only guarantees that a shutdown cut short cannot leave the process hanging.

### ADR-022 Default models (Phase 3, 2026-11-19)
**Context:** The feasibility study called for a 3–4 B Q4 Balanced model. The owner approved `qwen3:4b` + `qwen3:1.7b`. Benchmarking showed that `qwen3:4b` now resolves to the **Qwen3-4B-Thinking-2507** weights (registry layer identical to `qwen3:4b-thinking-2507-q4_K_M`):
- with thinking off, its reasoning leaks into the answer;
- with thinking on, it spent 300 tokens (24.6 s) reasoning without producing an answer.

**Decision:** Balanced = `qwen3:4b-instruct` (Qwen3-4B-Instruct-2507, 2.50 GB, Apache-2.0), owner-approved swap; Fast = `qwen3:1.7b` (hybrid Qwen3 that honours `think:false`). `qwen3:4b` was removed, and stays in the catalog marked "thinking, not for everyday chat".

**Consequences:**
- Answers come without reasoning traces.
- Benchmarks now record `done_reason`, so a model that runs out of tokens instead of answering is visible.
- Future tag changes are caught by re-benchmarking.

### ADR-023 External vs managed Ollama (Phase 3)
**Context:** The Ollama installer runs a tray app that starts the server at sign-in on 127.0.0.1:11434.

**Decision:**
- If a server answers, JARVIS uses it as **external** and never stops it.
- If none answers and `models.manage_ollama` is on, JARVIS starts a private `ollama serve`. It runs under the Job Object at below-normal priority, with `OLLAMA_NO_CLOUD=1`, one model and one request at a time, models in `models.models_dir`, and a watchdog that restarts it at most 3 times in 5 minutes.

**Consequences:**
- Works with or without the tray app.
- With the external server, server-level limits are the app's; JARVIS's resource guard (unload other large models, memory check) still applies per request.

### ADR-024 Chat latency: stable prompt prefix, pre-warm, idle-only background jobs (Phase 4, 2026-11-19)
**Context:** The first working chat answered in 7–10 s with a warm model. Three causes were measured:
- the persona was long (~900 tokens) and contained the time to the minute, so Ollama's prompt cache never matched and the whole prefix was re-read each turn (≈53 tokens/s);
- the auto-title job ran right after each answer on the Fast model; with one model slot, loading it unloaded Balanced, so the next message paid a full reload;
- a cold model costs ~6 s to load and nothing hid it.

**Decision:**
- The persona is short (~280 tokens) and contains only the date, so the prefix is byte-identical all day. It states plainly what JARVIS *can* do in chat (long essays, code, the whole conversation) before what it cannot do yet: with only the "cannot" list plus "answer concisely", qwen3:4b-instruct refused a 1 500-word essay, claiming it could not write long-form content or keep context (found by the live GUI stall test).
- Titles and rolling summaries run only after 15 s without a new turn in that conversation, and ModelManager unloads other models only when free memory would drop below 1.5 GB.
- Typing in the composer pre-warms the conversation's model as a low-priority `chat.prewarm` task, at most once per 120 s per conversation.

**Consequences:**
- Warm first token 0.11–0.54 s.
- Cold start still 6.4–7.5 s, but usually hidden by pre-warm.
- Titles appear about 15 s after the user stops chatting rather than immediately.
- Pre-warm keeps the model loaded a little longer than strictly needed; it never loads a model the user has not configured.

### ADR-025 Full CPU speed while an answer streams (Phase 4, 2026-11-19)
**Context:** The real-model GUI test (1 100 tokens from qwen3:4b-instruct) showed GUI stalls of 113–282 ms, though NFR-PERF-001 allows 100 ms; the same test measured 21 ms on other runs. Profiling showed the Markdown render, about 4 ms on an idle CPU, taking 30–70 ms, with no garbage-collector pauses. The CPU has 6 cores and the model uses 4, so it was not simply CPU starvation. Windows 11 power throttling (EcoQoS) moves a process whose window is not in front onto efficiency cores at low clock speed. With throttling switched off for JARVIS, the same stream's slowest render was 3.9 ms and the longest gap 27 ms, with generation speed unchanged (9.0–9.5 tokens/s).

**Decision:**
- `ui/power.py` `PowerQoS` asks Windows not to throttle **JARVIS's own process** only while an answer streams. It is reference-counted and keyed by the message being written; the decision goes back to Windows when the last answer finishes, with a safety release on every finished `chat.turn` task and at shutdown.
- Other programs, including Ollama, are never changed.
- Also: a message that is not visible (the hidden floating window follows the same conversation) defers its render until shown, and the render interval adapts to 4× the last render's cost (66–400 ms).
- An above-normal GUI thread priority was tried first. It reduced the stalls (17 → 2) but did not remove them, so it was dropped in favour of this.

**Consequences:**
- Real-model streaming: longest GUI gap 19–30 ms in repeated runs.
- Slightly higher power use while an answer is being written (the model already keeps 4 cores busy then); none while idle.
- Wall-clock budget tests are marked `timing` and `scripts/check.ps1` runs them in a second pass without coverage.


### ADR-026 Security core shape (Phase 5, 2026-11-19)
**Context:** Prompt 05 sketched the security core as many small files and left a few behaviours open.

**Decision:**
- **Tools run as tasks.** A tool call made outside a task (UI, developer panel) runs as a TaskManager task of the tool's resource class, so it appears on the Tasks page, respects slots and can be cancelled. A call made inside a task (an agent turn, Phase 6) runs inline in that task's slot.
- **Repositories** for tool calls, approvals, grants and workspaces live in one module (`data/repos/security.py`); the audit log has its own module because of the hash chain.
- **`workspaces` table** is created in Phase 5 (migration 0004) without `project_id`; Phase 8 adds the column (docs/10 §4).
- **Persona honesty:** the `tools` capability means the engine exists. The persona tells the model it can "use tools" only when `system_agent` (Phase 6) is available, so the model never claims to use tools it cannot call.
- **Safe mode:** an invalid policy file starts JARVIS with a built-in read-only policy rather than refusing to start. The tools capability then shows *Experimental* with the reason.

**Consequences:**
- Every tool call is visible in Tasks and Activity, and is audited, even when it's denied before running.
- One place (`tools/executor.py`) calls `Tool.run`; a static test enforces this.

### ADR-027 Tool use in chat: router, native tool calls, high-level tools (Phase 6, 2026-11-19)
**Context:** Prompt 06 asked for a single-agent loop using the `Decision` JSON schema. Measured on this laptop:
- the definitions of all 29 tools cost ~3 000 prompt tokens: about a minute of prompt reading when not cached, and three quarters of the 4 096-token context;
- qwen3:4b-instruct took detours with generic tools (creating folders before a move, stopping after listing);
- "by file type" pulled in the window-control tools because of the word "type" (+1 000 tokens).

**Decision:**
1. **Router.** A deterministic keyword router (`agents/router.py`) offers only relevant groups: files, create, apps, system (needs a "this machine" cue), commands, window control (needs "type into", "click" or "button"), install, and permanent delete (only when asked). Plain chat gets no tools.
2. **Native tool calling.** Ollama `tools` replace the `Decision` schema: an answer is text, tool calls are tool calls, and asking the user is a question in the text.
3. **High-level tools.** These are added where a small model struggles. `fs.organize` sorts a folder by type in one call; it's still previewed, approved, journaled and undoable.
4. **Explicit outputs.** Tool outputs carry the figures the model needs (`memory_used_gb`), because the model reported free memory as used.
5. **Limits.** 6 steps and 12 tool calls per turn; the final step answers without tools.

**Consequences:**
- Measured with the real model: organising a folder in one approved call (25–57 s); a disk/RAM answer with correct figures (22–40 s); plain chat 3–6 s.
- Requests outside the router's vocabulary get no tools, so the model says it can't do that and the user rephrases. Nothing runs by accident.

### ADR-028 Browser automation uses the installed Chrome, with Edge as fallback (Phase 7, 2026-11-19)
**Context:** The plan (docs/07, prompt 07) chose Microsoft Edge through Playwright's `msedge` channel. The owner asked for Chrome. Both are installed (Chrome 157, Edge) and share the Chromium engine that Playwright drives.

**Decision (approved by the owner):**
- `browser.channel` setting, default `chrome`; `msedge` is used automatically if Chrome is missing or fails to start.
- Either way JARVIS uses **its own profile folder** (`<data>/browser_profile`). The owner's real Chrome and Edge profiles stay on the sensitive-path denylist and are never opened.
- No browser download: `playwright install` is never run; only the installed browsers are used.

**Consequences:**
- FR-WEB-001 now reads "installed Chrome (Edge as fallback)".
- Chrome updates itself often; if an update ever breaks the connection, the Edge fallback keeps automation working and the reason is logged.
- The JARVIS window starts logged out of every site, as it would have with Edge.

### ADR-009 result (Phase 8, 2026-11-19)
**Status:** gate open. Semantic search is **not implemented**.
- **Harness:** `scripts/eval_memory_search.py`. It copies the real database to a temporary folder first, so the real one is never touched. It runs a JSON query set and reports recall@5. The threshold is 0.80, and a decision needs at least 50 real queries.
- **Self-test (synthetic, not evidence):**
  - With all-words matching only, recall@5 was 0.20, because natural questions contain words the memory does not.
  - All-words-then-any-word matching was added. It is still keyword search, with no model.
  - Recall@5 is now 0.85 (17 of 20). The 3 misses are true paraphrases (LIM-29).
- **Next:** when the owner has used memory for a while, they write ≥ 50 real queries (with consent; the file stays local) and run the script.
  - If recall@5 < 0.80, a local embedding model will be proposed, with size, RAM and licence shown first, plus `sqlite-vec` or brute-force cosine in the same database, with owner approval.
  - Otherwise keyword search stays.

### ADR-029 Explicit "remember …" is saved without the model (Phase 8, 2026-11-19)
**Context:** asking a 4B model to call a save tool is slow and unreliable. It also adds an approval for something the user just asked for in plain words.
**Decision:**
- A deterministic parser (`memory/suggestions.py`) recognises explicit requests ("remember that …", "note that …", "don't forget …"; never questions).
- It saves the item as user-originated with a heuristic kind, before the turn.
- The answer confirms the save and shows a card with Edit and Forget.
- Everything the *assistant* proposes goes through `memory.suggest` and needs the user's acceptance.

**Consequences:**
- SC-08 works without depending on the model.
- A misclassified kind can be fixed with one click.
- The parser is conservative: anything it does not recognise is not saved.

### ADR-030 Tamil support: Whisper small + Windows voices through WinRT (Phase 9, 2026-11-19)
**Context:** The owner needs Tamil. Whisper base is weak in Tamil, and Piper has no Tamil voice.
**Decision:**
- **Recognition:** English uses base.en (fast). Tamil and "detect the language" use the multilingual small model (486 MB, owner-approved). The worker keeps one model loaded at a time.
- **Speech output:** sentences in Tamil script are read by a Windows Tamil voice (*Microsoft Valluvar*, a free Windows language feature the user adds) through the WinRT speech API (`winrt-*` MIT bindings), which also reaches the newer voices that SAPI cannot. English stays on Piper.

**Consequences:**
- About 634 MB of speech models.
- Tamil output depends on a Windows component the user installs.
- Tamil accuracy is unmeasured until the owner tries it (LIM-33).

### ADR-031 Wake word without the openwakeword package (Phase 9, 2026-11-19)
**Decision:** run openWakeWord's published ONNX models (mel-spectrogram, embedding, hey_jarvis) directly with onnxruntime, reproducing its streaming feature pipeline (80 ms chunks, 76-frame window, 16 embeddings).
**Rejected:** `pip install openwakeword`, which pulls scipy and scikit-learn (~45 MB) used only for training.
**Consequences:**
- A small module (`voice/wakeword.py`) we maintain.
- Verified: 0.999 on "Hey Jarvis" against < 0.3 on other speech, at 1.5 % of one core.

### ADR-032 Voice goes through the chat composer (Phase 9, 2026-11-19)
**Decision:**
- A transcript is not executed or sent by the voice service. It is published, placed in the composer, and sent after a short, visible pause (editable, cancellable), then answered through the normal chat → tool → permission path.
- Approvals are never given by voice.

**Consequences:**
- Misrecognised speech can be caught before it is sent.
- Voice adds no new route to actions.

### ADR-033 Vision model: qwen3-vl:2b-instruct, not the default tag (Phase 10, 2026-11-19)
**Context:** Ollama's `qwen3-vl:2b` tag is the *thinking* variant. Measured on this laptop:
- it reasons silently even with `think: false`;
- with short limits the answers came back empty;
- answers took about 14 s longer.

**Decision:** the catalog offers `qwen3-vl:2b-instruct` (same size and licence). The owner approved swapping it in and the thinking variant was deleted.
**Consequences:** direct answers; about 35–50 s per new image on this CPU.

### ADR-034 Patches: find/replace edits or unified diffs, applied strictly (Phase 11, 2026-11-19)
**Context:** Small models produce unified diffs with wrong line numbers and missing context.
**Decision:**
- `dev.propose_patch` also accepts find/replace edits (exact, unique text from `dev.read_files`), and JARVIS builds the diff itself.
- Unified diffs are applied by locating each hunk's old lines by content. The stated line number only breaks ties, and ambiguity or missing context is a conflict: never fuzzy.
- Hashes are checked at apply, validation is all-or-nothing, and originals are backed up for revert.

**Consequences:**
- The model's patches apply only when they match the file exactly.
- The live model fixed a bug through edits on its first try.

### ADR-035 Project commands run in the project's environment (Phase 11, 2026-11-19)
**Decision:**
- Dev commands are command templates.
- "python" means the project's `.venv` (or `uv run` for pyproject projects).
- The child environment excludes JARVIS's virtual environment and the Store Python stub.
- JARVIS's installation can never be a dev workspace.

**Consequences:** installing project dependencies never changes JARVIS. A live test checks that `uv sync` of a FastAPI project leaves JARVIS's site-packages untouched.

### ADR-036 Image tools without new dependencies; generation only through ComfyUI (Phase 12, 2026-11-19)
**Decision:**
- Classic operations use Pillow.
- Background removal runs the ISNet ONNX model directly with onnxruntime (already installed for voice), without the `rembg` package and its dependencies.
- AI upscaling is deferred: no official ONNX release exists, and community conversions are not trusted.
- The experimental OpenVINO text-to-image path was not installed (owner's choice). Generation works only through a ComfyUI the user runs on localhost.

**Consequences:**
- No new packages.
- One 179 MB model.
- An honest "not available" answer for generation and video requests.

### ADR-037 Orchestrator: keyword routing to agents, explicit plans only across agents (Phase 14, 2026-11-20)
**Context:** prompt 14 asks for an LLM router with a structured `Decision` per request. On this laptop every extra model call costs seconds, and tool turns already take 20–60 s (LIM-24). The routing evaluation (`scripts/eval_routing.py`, 64 fixed requests, 68 in the final version) measured:
- keyword router: 93.8 % (95.6 % on the final 68), about 0.1 ms per request;
- LLM router on qwen3:4b-instruct: 78.1 %, median 1.8 s per request (it planned simple web questions and missed "remember…");
- LLM router on qwen3:1.7b (thinking off): 53.1 %, median 1.4 s.

**Decision:**
- Agents come from `config/agents.toml`. Each agent has an allowlist, a maximum level, a model profile and limits, and owns keyword-router groups. The file is validated at start-up; a pattern that matches no tool stops start-up.
- The keyword router picks the agent. One matched agent (or the one the request's verbs point to) runs the chat turn with only its tools. These are offered to the model *and* enforced by the executor through `ExecutionContext.allowed_tools` / `max_level`. Requests touching several agents without sequence run as the main assistant with the matched tools. The LLM router stays available as a setting (`agents.router = "llm"`).
- A plan is written only when at least two agents each have their own action verb and the request is sequenced ("then", "and"…). The planner's structured `Plan` is validated (agents enabled, tools in scope, step ids) and repaired once; otherwise the user is asked. Nothing runs until the user presses Run. Plans carry descriptions, never tool calls, and are fixed once approved, so content read during a run cannot add steps (SC-19).
- Steps run as child tasks (`agent.step`, I/O slot) of the run (`agent.run`, LLM slot). The hand-off is the previous steps' answers and artifacts, with their trust level; untrusted hand-offs make the next step's tool calls untrusted (asked).
- Verification: deterministic checks first (`tool_ok`, `file_exists`, `url_contains`, `tests_passed`, `answer_nonempty`); an LLM yes/no only for `llm`. Retryable failures are retried at most twice. Otherwise the run stops with Retry / Skip / Cancel.
- Loop detection is shared with chat turns: the same call a third time is refused, and three steps without progress stop the run.
- `AgentSpec` gains `capability` and `routes`, and `PlanStep.success_check` is a closed vocabulary (`SuccessCheck`). CONTRACT_VERSION 0.3.0.

**Consequences:**
- Chat speed is unchanged: no extra model call for routing.
- Agents are strict security boundaries, enforced twice.
- Multi-agent requests cost one planner call (about 20–40 s) and one click.
- Keyword routing misses unusual phrasings: the main assistant then handles them with the matched tools, as in Phase 13.

### ADR-038 Task policy, resume and notifications (Phase 15, 2026-11-20)
**Decision:**
- A synchronous resource-policy gate before heavy background tasks start (battery, free memory, llm + cpu_heavy pairing), with event-driven wake-ups and a per-task "Start anyway". Interactive work is exempt.
- Resume and retry rebuild a task from its record through a per-kind resumer, using the same task id with `attempt + 1`.
  - Only kinds with a real checkpoint or an idempotent re-run register a resumer: indexing, model downloads, media transcription, subtitles and summaries.
  - Plans, file batches and administrator tasks are re-run only by the user.
- Notifications follow each task's `notify` value (stored in migration 0007) through Qt tray messages; no toast library is added, and a click opens the task. Do Not Disturb silences Windows notifications only.
- History older than 90 days is purged daily.
- `TaskSnapshot.notify` is added; CONTRACT_VERSION 0.3.1.

**Consequences:**
- No new dependencies.
- Heavy work never drains a low battery unasked, and chat stays responsive.
- After a crash, the long jobs that matter continue from their checkpoints, and nothing changes files without being asked again.

### ADR-039 Packaging: PyInstaller one folder, four programs on one runtime, per-user Inno Setup (Phase 18, 2026-11-20)
**Context:** v1.0 must install without administrator rights, start quickly and keep helper processes (speech recognition, speech output, the elevated helper) working. From source, helpers run as `python -m …`; a packaged build has no Python command line.

**Decision:**
- PyInstaller one-folder build (faster start and fewer antivirus false alarms than one-file; no UPX). One spec builds `jarvis.exe` (windowed) and three console helpers (`jarvis-stt.exe`, `jarvis-piper.exe`, `jarvis-elevated.exe`, always started hidden) into one folder sharing `_internal\`.
- `core/launch.py` is the only place that turns "run this helper module" into a command line: `python -m module` from source, the matching `.exe` when frozen. The elevated helper clears the DLL search path before importing anything.
- Inno Setup per-user installer into `%LOCALAPPDATA%\Programs\JARVIS`; data stays in `%LOCALAPPDATA%\JARVIS`; uninstall asks before deleting data (default keep). No code signing (₹0): SHA-256 checksums published instead.
- Models and external tools (Ollama, FFmpeg, Piper voices) are not bundled; the app's own pages install them with size and licence shown.
- Start-up: pages are built on first use, labels become selectable on first click, Qt's one-time stylesheet and font work overlaps the service start.

**Consequences:**
- Dev-only `pyinstaller`; Inno Setup installed by the owner's approval. Release folder ~530 MB, installer ~170 MB.
- Source and packaged builds start helpers the same way, so tests on source cover the packaged paths; `scripts/smoke_test_build.py` checks the built folder and the installed copy.
- Cold start remains above the 3 s target (imports of pydantic, httpx, PySide6, numpy); compiling with Nuitka is the next option and needs its own ADR and the owner's approval (prompt 18 §8.8).
