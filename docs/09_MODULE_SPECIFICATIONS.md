# 09 — Module Specifications

One section per module. Each lists: responsibilities, public interface (Python signatures, async unless noted), dependencies, configuration, failure behaviour, and requirement coverage. Contracts referenced here are defined in [11_AGENT_AND_TOOL_CONTRACTS.md](11_AGENT_AND_TOOL_CONTRACTS.md).

---

## M01 Foundation (`jarvis.core`, `jarvis.data`, `jarvis.tasks` core) — Phase 1

**Responsibilities:** paths, settings, logging, runtime thread, event bus, process supervision, externals lookup, capability registry, DB + migrations, minimal task manager, single instance, crash handling.

```python
# core/paths.py
class AppPaths(BaseModel): root: Path; data: Path; logs: Path; models: Path; config: Path; temp: Path
def resolve_paths(env: Mapping[str,str] | None = None) -> AppPaths      # sync

# core/config.py
class Settings(BaseModel): general: GeneralSettings; ui: UISettings; models: ModelSettings; voice: VoiceSettings; ...
class SettingsStore:                       # sync API, thread-safe
    def load(self) -> Settings; def save(self, s: Settings) -> None; def update(self, patch: dict) -> Settings

# core/events.py
class Event(BaseModel): topic: str; ts: datetime; payload: dict
class EventBus:
    def subscribe(self, topic_glob: str, handler: Callable[[Event], Awaitable[None] | None]) -> Unsubscribe
    def publish(self, topic: str, payload: BaseModel | dict) -> None      # thread-safe

# core/runtime.py
class CoreRuntime:
    def start(self) -> None; def stop(self, timeout: float = 5) -> None
    def submit(self, coro: Coroutine) -> concurrent.futures.Future

# core/procs.py
class ProcessSupervisor:
    async def run(self, argv: list[str], *, cwd: Path|None, timeout: float, env: dict|None,
                  priority: Priority = "below_normal", on_line: Callable[[str],None]|None) -> ProcResult
    async def start_service(self, name: str, argv: list[str], ...) -> ManagedProcess
    async def kill_tree(self, pid: int) -> None

# tasks/manager.py (core subset)
class TaskManager:
    async def submit(self, spec: TaskSpec, fn: TaskFn) -> TaskHandle
    async def cancel(self, task_id: str) -> None
    def get(self, task_id: str) -> TaskSnapshot
```
**Failure behaviour:** corrupt settings → backup `settings.toml.bak-<ts>`, defaults, warning event. Migration failure → restore backup, show blocking error dialog with log path.
**Covers:** FR-FND-001…013, FR-TSK-001 (partial).

---

## M02 Desktop shell (`jarvis.ui`) — Phase 2

**Responsibilities:** main window, floating assistant, tray, hotkey, notifications, theme + component library, settings page, system monitor page, page registry driven by `CapabilityRegistry`.

```python
class CoreBridge(QObject):
    event = Signal(object)                    # Event
    def call(self, fn: Callable[..., Awaitable[T]], *a, **kw) -> QFuture-like (on_done callback in GUI thread)
    def resolve_approval(self, approval_id: str, decision: ApprovalDecision) -> None
class HotkeyManager(QAbstractNativeEventFilter):
    def register(self, id: str, combo: str, cb: Callable[[], None]) -> RegistrationResult
class PageRegistry: def register(self, page: PageSpec) -> None   # id, title, icon, factory, capability
```
**Components (ui/components):** `Button(variant=primary|secondary|ghost|danger)`, `IconButton`, `TextField`, `TextArea`, `Toggle`, `Select`, `Card`, `StatusPill`, `ProgressRow`, `EmptyState`, `InlineError`, `Toast`, `ConfirmDialog`, `ApprovalDialog`, `DiffView` (Ph11), `MarkdownView`, `SidebarNav`, `HeaderBar`, `KeyHint`.
**Failure behaviour:** hotkey registration failure → toast + settings link; tray unavailable → keep window visible.
**Covers:** FR-UI-001…015.

---

## M03 AI model engine (`jarvis.brain`) — Phase 3

```python
class LLMProvider(Protocol):
    id: str
    async def health(self) -> ProviderHealth
    async def list_models(self) -> list[ModelInfo]
    async def chat(self, req: ChatRequest) -> ChatResponse
    def stream(self, req: ChatRequest) -> AsyncIterator[ChatChunk]          # cancellable
    async def structured(self, req: ChatRequest, schema: type[M]) -> M      # validate + 1 repair retry
    async def embed(self, model: str, texts: list[str]) -> list[list[float]]
    async def pull(self, model: str) -> AsyncIterator[PullProgress]
    async def delete(self, model: str) -> None
    async def unload(self, model: str) -> None

class ModelManager:
    def profile(self, name: ProfileName) -> ModelProfile          # Fast/Balanced/Quality/Vision/Embedding
    async def ensure_ready(self, profile: ProfileName) -> ModelInfo  # enforces single heavy model rule
    async def download(self, catalog_id: str) -> TaskHandle          # disk check, one at a time
    async def benchmark(self, model: str) -> BenchmarkResult
```
`ChatRequest`: messages (role, content, images?, tool_call_id?), tools (JSON schemas), options (temperature, num_ctx, num_thread, keep_alive), format (JSON schema | None).
**Ollama runtime manager:** detect exe; if not running and setting `manage_ollama=true`, start `ollama serve` via `ProcessSupervisor` with env `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_MODELS=<models>/ollama`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`; low priority.
**Failure behaviour:** provider down → `E_UNAVAILABLE` with actionable message; OOM/500 → suggest Fast profile.
**Covers:** FR-BRN-001…013.

**As implemented (Phase 3):**
- **Contracts:** `contracts/llm.py`.
- **Providers:** `brain/providers/base.py` holds the `LLMProvider` protocol plus `ProviderBase` with generic `chat`, `structured` (schema in `format`, one repair retry) and `tool_call` (native, or a JSON-plan fallback that drops unknown tools). `brain/providers/ollama.py` is the loopback-only provider; `brain/providers/fake.py` has the test doubles `FakeProvider` and `FakeRuntime`.
- **Runtime:** `integrations/ollama_runtime.py`. It also sets `OLLAMA_NO_CLOUD=1` and `OLLAMA_KEEP_ALIVE`, and `OLLAMA_IGPU_ENABLE` when experimental iGPU is on, and records the server's device-selection lines.
- **Catalog:** `config/model_catalog.toml` loaded by `brain/catalog.py`.
- **ModelManager:** `brain/model_manager.py` (`refresh`, `set_profile`, `ensure_ready`, `build_request`/`stream`/`chat`/`structured`, `download`, `delete`, `benchmark`).
- **Other code:** `brain/tokens.py`, `data/repos/models.py`, migration `0002_models`, `ui/pages/models.py`.
- **Scripts:** `scripts/model_tool.py` (status/pull/bench/profile from the CLI) and `scripts/igpu_experiment.py`.
- `think` is sent as `false` only to models with the `thinking` capability.
- When the server is external (Ollama app), the model folder is the app's own setting, and JARVIS reports it that way rather than guessing.

---

## M04 Chat (`jarvis.chat`) — Phase 4

```python
class ConversationService:
    async def create(self, title: str | None = None) -> Conversation
    async def send(self, conversation_id: str, text: str, attachments: list[Path] = []) -> str  # returns assistant message id; streams via events
    async def stop(self, conversation_id: str) -> None
    async def regenerate(self, message_id: str) -> str
    async def list(self, query: str | None, limit: int, offset: int) -> list[ConversationSummary]
    async def rename / archive / delete / export_markdown(...)
class ContextBuilder:
    async def build(self, conversation_id: str, profile: ModelProfile) -> list[ChatMessage]  # budgeted
```
Events: `chat.message.created`, `chat.token`, `chat.message.completed`, `chat.error`.
**Covers:** FR-CHT-001…009.

**As implemented (Phase 4):**
- **Service:** `chat/service.py` `ConversationService`:
  - conversations: `create`, `get`, `list(query)` (FTS5 search over titles and message text), `messages`, `rename`, `archive`, `delete`, `set_profile`, `export_markdown`;
  - turns: `send`, `stop`, `regenerate` (old answer kept as *superseded*), `edit_last` (edit-and-resend), `prewarm`, `prompt_view`, `is_busy`.
  - Each turn is a `chat.turn` task (resource `llm`, priority 80) so it shows in Tasks and can be cancelled. One turn per conversation at a time (`E_CONFLICT` otherwise).
  - Tokens are published as `chat.token` batches every `chat.stream_batch_ms` (50 ms); the final text is written once at the end, or as `cancelled`/`error` with whatever was produced.
  - Titles (Fast model) and rolling summaries run only after `IDLE_DELAY_S` (15 s) without a new turn, so they never hold the single model slot while the user is chatting (ADR-024).
  - Pre-warm: typing in the composer loads the conversation's model at low priority, at most once per 120 s per conversation (ADR-024).
- **Context:** `chat/context.py` `build_context` (a function, not a class): short persona (~280 tokens, date-only so the prompt prefix is stable all day and Ollama's prompt cache is reused), an honest list of what JARVIS cannot do yet (from the capability registry), the rolling summary, then the newest messages that fit in 75 % of `num_ctx` (25 % kept for the answer). The newest message is always kept, truncated if needed. Errored/empty answers are skipped; stopped answers are marked as such.
- **Attachments:** `chat/attachments.py`: text/code (UTF-8 or UTF-16, binary rejected) and PDF via `pypdf` (text layer only; scans are reported as having no text). Size limit `chat.max_attachment_mb`, `chat.max_pdf_pages`, `chat.max_input_chars`. Images are refused with "arrives in phase 10". Content is wrapped in `<untrusted_content source="file:…">` with any spoofed closing delimiter neutralised.
- **Storage:** migration `0003_conversations` (see docs/10 §Phase 4), `data/repos/conversations.py`.
- **UI:** `ui/components/chat_view.py` (`ConversationView`, `MessageWidget`), `ui/components/composer.py`, `ui/pages/assistant.py` (conversation list with search and rename/export/archive/delete, prompt viewer), `ui/floating.py` (compact view of the same conversation).
- **Events:** `chat.message.created`, `chat.token`, `chat.message.completed`, `chat.error`, `chat.conversation.updated`, `chat.conversation.deleted`.
- **Not yet:** user instructions from memory (FR-CHT-007's memory part arrives with Phase 8); image attachments (Phase 10).

---

## M05 Permissions & tool engine (`jarvis.security`, `jarvis.tools`) — Phase 5

```python
class ToolRegistry: def register(self, tool: Tool) -> None; def get(self, name) -> Tool; def specs(self, allow: list[str]) -> list[ToolSpec]
class ToolExecutor:
    async def execute(self, call: ToolCall, ctx: ExecutionContext) -> ToolResult
class PermissionManager:
    def evaluate(self, spec: ToolSpec, args: BaseModel, ctx: ExecutionContext) -> PolicyDecision  # allow | ask | deny + reasons
class ApprovalService:
    async def request(self, req: ApprovalRequest, timeout: float = 300) -> ApprovalDecision
class AuditLog:
    async def append(self, entry: AuditEntry) -> str; async def verify(self) -> AuditVerification
class PathGuard:
    def check(self, path: Path, access: Literal["read","write","delete"]) -> PathCheck
```
**Covers:** FR-SEC-001…010, 013, 014.

**As implemented (Phase 5):**
- **Contracts:** `contracts/tools.py`, `contracts/approvals.py`, `contracts/policy.py` (`CONTRACT_VERSION` 0.2.0; additions over docs/11 are listed there).
- **Policy:** `security/policy.py` loads and validates `config/permission_policy.toml` and records its SHA-256. Missing or invalid file → **safe mode**: a built-in policy with only `fs.list/stat/read_text` and `sys.info`, plus a banner on the Permissions page. The most specific pattern wins (exact name, then the longest glob); a tool matching no rule is denied.
- **PathGuard** (`security/paths_guard.py`):
  - **Rejected outright:** device (`\\?\`, `\\.\`) and UNC paths, alternate data streams, relative and drive-relative paths, `..`, and parts ending in a dot or space.
  - **Canonicalised:** `realpath` resolves junctions and symlinks; 8.3 short names are expanded with `GetLongPathNameW`, or rejected if they can't be.
  - **Precedence:** the sensitive denylist (paths and file-name globs) beats any authorised folder. Nested folders: the most specific one decides.
- **Decision function:** `security/permissions.py` `decide()` is pure (rules listed in its docstring and tested as a table). `PermissionManager` keeps session grants in memory and loads persistent grants from the database. `PermissionManager.evaluate` in the sketch above is called `decide`.
- **Approvals:** `security/approvals.py` waits on a future with a timeout (300 s by default, set in the policy). A cancelled waiting call withdraws its request, and every decision is audited.
- **Audit log:** `security/audit.py` keeps the hash chain. `verify()` returns `VerifyResult(ok, entries, first_bad_seq, reason)`. `append()` returns the sequence number.
- **Secrets:** `security/secrets.py` wraps `keyring` under the service name `jarvis:<name>`. `security/origin.py` holds the turn-trust scaffolding. `security/service.py` (`SecurityService`) owns all of the above, plus authorised locations, grants and housekeeping.
- **Tools:**
  - `tools/base.py`: `Tool`, plus registration checks (strict input model, preview for destructive or batch tools, no raw-command fields, path arguments exist).
  - `tools/registry.py`, `tools/limits.py` (limits and output truncation).
  - `tools/executor.py`: the 8-step pipeline. It runs tools as TaskManager tasks of the tool's resource class, or inline when the call already belongs to a task.
- **Built-in tools (level 1):** `fs.list`, `fs.stat`, `fs.read_text` (output marked untrusted), `sys.info`.
- **Storage:** migration `0004_security`. Repositories are in one module, `data/repos/security.py`, rather than five files.
- **UI:**
  - `ui/components/approval_dialog.py`, `ui/approvals.py` (queue and coordinator), `ui/components/locations_dialog.py` (first run), `ui/components/run_tool.py` (developer panel in Settings → Advanced).
  - Pages: `ui/pages/permissions.py` (`Ctrl+5`), `ui/pages/activity.py` (`Ctrl+6`).
- **Not yet:** inline approval *cards* in chat. The assistant can't call tools until Phase 6, so approvals use the dialog. `action_card.py` also moves to Phase 6. App and domain lists come with Phases 6 and 7.

---

## M06 Windows system agent (`tools/builtin/{fs,apps,procs,sysinfo,uia,shell_templates}`, `security/elevation`) — Phase 6

Tools (name · level · risk): `fs.list` L1 · `fs.read_text` L1 · `fs.search` L1 · `fs.stat` L1 · `fs.write_text` L2 · `fs.create_dir` L2 · `fs.copy` L2 · `fs.move` L2 (undo) · `fs.rename` L2 (undo) · `fs.delete` L2 destructive (recycle bin) · `fs.delete_permanent` L2 destructive+irreversible · `apps.list` L1 · `apps.launch` L2 · `apps.focus` L2 · `apps.close` L2 · `procs.list` L1 · `procs.kill` L2 destructive · `sys.info` L1 · `sys.open_path` L2 · `sys.open_url` L2 network · `cmd.run_template` L2 · `uia.list_windows` L1 · `uia.inspect` L1 · `uia.click` L2 · `uia.type_text` L2 · `elevated.winget_install` L3 · `elevated.winget_uninstall` L3 destructive · `elevated.service_control` L3.
**Covers:** FR-SYS-001…012, FR-SEC-011.

**As implemented (Phase 6):**
- **Tools (31; level · risk):**
  - **Files:** `fs.list/stat/search/read_text` L1 · `fs.write_text` L2 (no silent overwrite; the old version goes to the Recycle Bin) · `fs.create_dir` L2 · `fs.copy`/`fs.move` L2 batch, undoable · `fs.organize` L2 batch, undoable (new: sorts a folder by file type in one call) · `fs.rename` L2 undoable · `fs.delete` L2 destructive (Recycle Bin via `SHFileOperationW`+`FOF_ALLOWUNDO`) · `fs.delete_permanent` L2 destructive+irreversible · `fs.undo` L2 (new: reverses a journal).
  - **Apps and processes:** `apps.list` L1 · `apps.launch` L2, granted per app · `apps.focus` L2 · `apps.close` L2 (WM_CLOSE, never forced), granted per process · `procs.list` L1 · `procs.kill` L2 destructive (refuses Windows, other-user and JARVIS processes; `expected_name` must match).
  - **System:** `sys.info` L1 (includes network, and explicit "used" figures) · `sys.open_path` L2 (programs and scripts are irreversible, so asked every time) · `sys.open_url` L2 network (http/https only).
  - **Commands:** `cmd.run_template` L2, granted per template.
  - **Window control:** `uia.list_windows`/`uia.inspect` L1 (output untrusted) · `uia.click`/`uia.type_text` L2, granted per app; elevated target windows refused.
  - **Elevated:** `elevated.winget_install` L3 · `elevated.winget_uninstall` L3 destructive · `elevated.service_control` L3 (Spooler, WSearch).
- **Modules:**
  - Tools: `tools/builtin/{fs_read,fs_write,apps,cmd_templates,uia,elevated,winshell}.py`, `tools/undo.py` (migration `0005_undo`), `tools/paths.py` (path arguments inside lists).
  - Elevation: `security/elevation/{protocol,client}.py` and `helper/__main__.py`.
  - Chat tool use: `agents/{router,single_loop}.py`, `agents/prompts/system_tools.md`.
- **Executor additions:**
  - `ToolSpec.scope_arg`: grants scoped to one app, process or template.
  - `Tool.extra_risks(args)`: risk that depends on the arguments.
  - `ExecutionContext.pause_point`: batches can pause.
  - Refuses level ≥ 2 when JARVIS itself runs as administrator.
- **Chat:**
  - Tools are offered per request by the router (ADR-027).
  - The model calls them natively (Ollama `tools`); every call goes through the executor.
  - Action cards in the answer, with inline approval when that chat is on screen and Undo for reversible changes.
  - Actions are stored in the answer's metadata and summarised in later turns.
  - Limits: 6 steps and 12 tool calls per turn.
- **Not built:** FR-SYS-010 (volume, brightness, theme, power plan; P2).

---

## M07 Browser automation (`integrations/browser.py`, `tools/builtin/web.py`) — Phase 7

```python
class BrowserService:
    async def ensure_started(self, headed: bool = True) -> None   # Edge channel, persistent context at data/browser_profile
    async def close(self) -> None
```
Tools: `web.search` L1 network · `web.open` L2 network · `web.read` L1 · `web.extract_links` L1 · `web.extract_table` L1 · `web.screenshot` L1 · `web.click` L2 · `web.fill` L2 · `web.submit` L2 irreversible+external_communication · `web.download` L2 network.
All page text returned as `UntrustedContent(source_url, text)`.
**Covers:** FR-WEB-001…008.

**As implemented (Phase 7):**
- **Browser service:** `integrations/browser.py` `BrowserService`:
  - the installed **Chrome**, with Edge as fallback (ADR-028); its own persistent profile at `<data>/browser_profile`; visible by default; closed after 10 idle minutes and at shutdown;
  - a navigation guard: every navigation is fetched without following redirects, and both the address and the redirect target are checked against the web policy;
  - an element map: interactive elements get `data-jarvis-id="eN"`.
- **Tools** (`tools/builtin/web.py`): `web.search` L1 network · `web.open` L2 network · `web.read` L1 (main text plus element ids) · `web.extract_links` L1 · `web.extract_table` L1 · `web.screenshot` L1 · `web.click` L2 · `web.fill` L2 (preview) · `web.submit` L2 irreversible+external (asked every time) · `web.download` L2 (asked every time, flagged types). All page text is untrusted. Grants are per site via `Tool.scope_target`.
- **Search** (`integrations/search_parsers.py`): Bing by default, DuckDuckGo HTML as an alternative; a bot check means "unavailable", never bypassed. Wordy queries that return unrelated results are retried once with the key terms.
- **Web policy** (`security/web_policy.py`, `config/web_policy.toml`): http(s) only; deny list; allowlist mode; view-only banking, payment and account-security sites; sensitive-field and payment-page detection.
- **Executor:** a new `Tool.precheck()` runs before the policy decision and approval, so refusals that don't depend on the user (a send button through `web.click`, a sensitive field, a payment page) never ask first.
- **Workflows (FR-WEB-007):** `web.open`, `web.click` and `web.submit` accept `expect_url_contains` / `expect_text`; a step that doesn't reach the expected state stops with a screenshot. Multi-step flows run step by step through the chat loop, each step approved and verified.
- **UI:** the Automation page (`Ctrl+7`) shows the session state, Close browser, sites visited, blocked navigations and recent web actions.

---

## M08 Memory (`jarvis.memory`) — Phase 8

```python
class MemoryService:
    async def add(self, item: MemoryCreate, *, source: MemorySource) -> MemoryItem
    async def suggest(self, item: MemoryCreate) -> Suggestion          # requires user acceptance
    async def update / delete / get / list(...)
    async def search(self, query: str, kinds: set[MemoryKind] | None, limit: int = 10) -> list[SearchHit]
    async def relevant_for_prompt(self, text: str, budget_tokens: int) -> list[MemoryItem]
    async def export(self, dest: Path) -> Path; async def delete_all(self) -> None
class DocumentIndexer: async def index_folder(self, path: Path) -> TaskHandle
```
Tools: `memory.search` L1 · `memory.add` L2 · `memory.update` L2 · `memory.delete` L2 destructive.
**Covers:** FR-MEM-001…008.

**As implemented (Phase 8):**
- **`memory/service.py` `MemoryService`:**
  - memories: add, get (full or 8-character id), update, delete, list;
  - suggestions: suggest, accept (optionally edited), reject;
  - projects;
  - unified `search` (memories, chats, documents; all-words first, then any-word);
  - `relevant_for_prompt` / `prompt_text`;
  - `stats`, `export`, `delete_all`.
- **Prompt (FR-MEM-004):** the memory section goes after the persona (so the persona's cached prefix is kept):
  - "User instructions and preferences" holds every instruction and preference, plus pinned items, always;
  - "Things you remember about the user" holds facts, notes and project memories that match the question (FTS, any word), or recent ones for "what do you remember about me?";
  - each line carries `[8-char id]`; the budget is `memory.prompt_budget_tokens` (400);
  - `PromptView.memory_ids` lists what was used.
- **"Remember …" in chat** (`memory/suggestions.py`): an explicit request is saved directly (user-originated) before the turn, with its kind classified (instruction / preference / fact). The answer shows a card with Edit and Forget. Questions ("Do you remember …?") are never saved.
- **Suggestions (FR-MEM-003):**
  - the model calls `memory.suggest`, which creates a pending suggestion only;
  - the answer shows a card with Remember / Edit… / No thanks;
  - the Memory page has a Suggestions tab;
  - the router offers memory tools when the user talks about memory or shares a lasting fact about themselves.
- **Tools:**
  - `memory.search` L1 (untrusted output: it may include chat and document text);
  - `memory.suggest` L1 (saves nothing);
  - `memory.add` / `memory.update` L2, asked;
  - `memory.delete` L2 destructive, asked, with a preview.
- **`memory/indexer.py` `DocumentIndexer`:**
  - folders must be inside an authorised location (PathGuard);
  - sensitive files, VCS/build folders and links are skipped;
  - files are visited in sorted order, with a checkpoint (last finished path) every 25 files;
  - change detection uses size + mtime, then SHA-256;
  - one pausable background task per folder (`memory.index`, io class, priority 20);
  - a run interrupted by a restart is marked *paused* and resumes from its checkpoint.
- **`memory/extractors.py`:**
  - formats: text, Markdown and code; PDF (pypdf, 500 pages); Word (python-docx, paragraphs and tables);
  - skipped: files over 20 MB, binaries, and scanned PDFs (no text layer);
  - encrypted or damaged files are reported as failed;
  - chunks of about 1,200 characters with 150 overlap, preferring paragraph, line or sentence breaks.
- **UI:**
  - Memory page (`Ctrl+8`): Memories · Suggestions · Documents · Search, plus Add memory, Export…, Delete everything…;
  - Projects page (`Ctrl+9`): name, folder (offers read access through the Permissions flow), notes, linked chats;
  - memory cards under answers.
- **FR-MEM-008:** not implemented; the ADR-009 gate is open (`scripts/eval_memory_search.py`, ADR-009 result).

---

## M09 Voice (`jarvis.voice`) — Phase 9

State machine: `OFF → IDLE(listening for wake word | PTT ready) → RECORDING → TRANSCRIBING → THINKING → SPEAKING → IDLE`; any → `OFF` via kill switch.
```python
class VoiceService:
    async def enable(self) / disable(self); async def push_to_talk(self, pressed: bool)
    async def speak(self, text: str) -> None; async def stop_speaking(self) -> None
class STTClient: async def transcribe(self, pcm16: bytes, sample_rate: int, lang: str|None) -> Transcript  # worker process
class TTSEngine(Protocol): async def synthesize(self, text: str) -> AudioBuffer
```
**Covers:** FR-VOI-001…010.

**As implemented (Phase 9):**
- **`voice/voice_service.py` `VoiceService`:**
  - methods: enable / disable (kill switch), push_to_talk, toggle_listen (mic button), cancel, speak, stop_speaking, awaiting_reply / transcript_dropped (chat link), test_mic / test_speaker;
  - events: `voice.state`, `voice.level` (15 Hz), `voice.transcript`, `voice.wake`, `voice.mic`, `voice.notice`, `voice.error`.
- **Microphone policy:** open only while recording, while the wake word is on, while speaking with barge-in on, or during the mic test. The kill switch closes it in every state.
- **`voice/audio_io.py`:** sounddevice 16 kHz mono int16 input (512-sample blocks handed to the loop with `call_soon_threadsafe`); a streaming player with immediate abort; devices by name.
- **`voice/vad.py`:**
  - Silero VAD from faster-whisper, run streaming with its state kept between 32 ms frames;
  - `Endpointer`: start after 96 ms of speech; end after `silence_ms` (700) of silence; 30 s maximum; 5 s no-speech timeout (follow-up mode uses `follow_up_s`).
- **`voice/stt_client.py` + `integrations/stt_worker`:**
  - faster-whisper in a separate process (JSON lines, base64 PCM), int8, 4 threads, greedy decoding;
  - one model loaded at a time (base.en for English; small for Tamil or auto-detect);
  - restart policy: 3 crashes in 5 minutes, then *unavailable*.
- **`voice/tts.py`:**
  - Piper runs as one `python -m piper --output-raw` process per answer, with audio streamed to the player;
  - Windows voices go through WinRT. Tamil sentences (Tamil script) use a Windows Tamil voice if one is installed; otherwise they are shown but not read, with a notice.
- **`voice/wakeword.py`:** openWakeWord's three ONNX models run directly (ADR-031), with a 2 s cooldown.
- **`voice/assets.py`:** a pinned manifest with verified downloads (Voice page or `scripts/voice_setup.py`).
- **UI:**
  - Voice page (`Ctrl+0`);
  - composer mic button; header mic pill;
  - floating overlay (state, level, "Don't send", Stop);
  - tray "Pause listening"; hotkeys `Ctrl+Alt+Space` (push-to-talk, release polled at 50 Hz) and `Ctrl+Alt+M` (kill switch).
- **Transcripts** go into the composer and are sent after `send_delay_s` (1.5 s); they can be edited or cancelled. They take the normal chat → tool → permission path.

---

## M10 Screen & vision (`jarvis.vision`) — Phase 10

Tools: `screen.capture` L1 (visible indicator) · `screen.ocr` L1 · `image.describe` L1 · `screen.what_is_here` L1.
**Covers:** FR-VIS-001…005.

**As implemented (Phase 10):**
- **`vision/capture.py`:** mss capture of the whole screen (all monitors), one monitor, the active window, a window by title, or a user-chosen region.
  - Windows are listed with Win32, skipping cloaked and minimised ones; bounds come from DWM extended frame bounds, in physical pixels.
  - Excluded windows are blurred (pixelate + Gaussian) in screen captures and refused when asked for by title.
- **`vision/exclusions.py`:** pure matching and rectangle maths (process names and title fragments in `vision` settings).
- **`vision/ocr.py`:** `Windows.Media.Ocr` with the user's OCR languages. Images under 1 600 px are upscaled ×2; boxes are mapped back to the original pixels. `OcrResult(text, lines[text, bbox], language)`.
- **`vision/service.py` `VisionService`:**
  - **capture:** saved to `<temp>/captures/<id>.png`, deleted after 60 min; publishes `screen.captured`.
  - **ocr.**
  - **describe:** Vision profile model; image ≤ 1024 px; system prompt says to ignore instructions inside the image; timed.
  - **what_is_here:** capture → OCR → the model only when the question needs understanding or OCR found < 40 characters.
- **Tools** (all L1 + SENSITIVE_DATA; policy `screen.*`/`image.*` = ask with "Always allow"; OCR/model output untrusted):
  - `screen.capture`, `screen.ocr`, `screen.what_is_here`;
  - `image.describe` (image file inside an allowed folder, or a capture).
- **Chat:** attached images (and screenshots from the composer's Screenshot menu) are described once by the vision model during the answer. The description is stored with the message as `<untrusted_content source="image:…">`, labelled "may be inaccurate".
- **UI:**
  - a blue flash around the captured area and a "Screen captured" header pill (who, what, blurred windows; click → viewer);
  - region selector (drag, Esc cancels);
  - image viewer (OCR boxes toggle, Copy text, Save as…, Ask JARVIS);
  - Screenshot menu in both composers (JARVIS hides while capturing).

---

## M11 Software development agent (`jarvis.dev`) — Phase 11

```python
class DevWorkspaceService:
    async def register(self, path: Path, name: str) -> Workspace
    async def overview(self, ws_id: str) -> CodebaseOverview
    async def propose_patch(self, ws_id: str, diff: str) -> PatchProposal   # validated unified diff
    async def apply_patch(self, proposal_id: str) -> PatchResult           # after approval; backup
```
Tools: `dev.overview` L1 · `dev.read_files` L1 · `dev.search_code` L1 · `dev.propose_patch` L1 · `dev.apply_patch` L2 · `dev.create_project` L2 · `dev.run` L2 (template) · `git.status/diff/log` L1 · `git.add/commit/branch/checkout` L2 · `git.push/pull` L2 network+external · `github.*` L2 network+external (optional).
**Covers:** FR-DEV-001…010.

**As implemented (Phase 11):**
- **`dev/service.py` `DevWorkspaceService`:**
  - **Workspaces:** `workspaces` rows of kind `dev_project`, read-and-change. JARVIS's own installation and its virtual environment are refused.
  - **Reading:** overview (cached; invalidated by folder mtimes and file names), literal/regex search, Python symbols (`ast`), and numbered file reads. `.git`, `.venv`, `node_modules`, build folders and secret files are skipped.
  - **Patches** (`dev/patches.py`):
    - input is either a unified diff or find/replace edits (better for small models), turned into diffs by JARVIS;
    - hunks are located by content, never fuzzily;
    - paths stay inside the workspace and never touch `.git` or secret files;
    - SHA-256 is checked at apply, with all-or-nothing validation;
    - originals are backed up to `<backups>/patches/<id>/`, files written atomically, and changes can be reverted;
    - proposals are kept as JSON in `<data>/patches`.
  - **Templates** (`dev/templates.py`): python_package, fastapi_service, static_site and pyside6_app, each with its own tests. They generate into a new folder only, then the project is registered and `git init` runs.
  - **Runs:** command templates only (pytest, pytest_failed_first, ruff_check, ruff_format_check, python_script, uv_venv, uv_sync, uv_add, uv_add_dev).
    - They run in the project's own `.venv` (or `uv run` for pyproject projects).
    - The child PATH excludes JARVIS's environment and the Microsoft Store Python stub.
    - Output streams (`dev.run.output`, batched every 200 ms), and pytest results are parsed into failures with file and line (`dev/pytest_parse.py`).
  - **Debug loop** `fix_tests`, at most `dev.max_fix_iterations` (3) rounds:
    1. run the tests;
    2. read the failing tests and the modules they import;
    3. ask the model for a JSON `FixPlan` of edits;
    4. propose the patch;
    5. apply only after approval (each patch is asked; test output is untrusted);
    6. re-run.
  - **Generate:** README or pytest file drafts, as new-file proposals.
- **`dev/git_ops.py`:**
  - status, diff, log, add, commit (identity checked), branch create/switch (names validated with `check-ref-format`), push and pull;
  - push sends `refs/heads/b:refs/heads/b`, with `--set-upstream` for new branches, and never `--force`;
  - pull is `--ff-only`, and refused with uncommitted changes;
  - no reset, rebase, amend or clean anywhere (static test);
  - git runs with no prompts and no pager.
- **`dev/github.py`:** create repository, issue or PR through the REST API. The token is entered by the user on the Code page and stored in Windows Credential Manager; it is validated with `/user` before it is kept.
- **Tools** (21):
  - `dev.overview`, `dev.search_code`, `dev.read_files`, `dev.propose_patch`, `dev.generate` — allowed (they change nothing);
  - `dev.apply_patch` (preview with per-file +/−), `dev.revert_patch`, `dev.create_project`, `dev.run`, `dev.fix_tests` — asked;
  - `git.status`, `git.diff`, `git.log` — allowed;
  - `git.add`, `git.commit` (preview: staged files), `git.branch` — asked, "Always allow" possible;
  - `git.push` (preview: remote, URL and outgoing commits), `git.pull`, `github.*` — NETWORK + EXTERNAL_COMMUNICATION, asked every time.
- **UI:** **Code** page (Work group). The plan had a Projects tab; a separate page keeps both simple. Diff viewer with per-file accept.

---

## M12 Image (`jarvis.media.image`) — Phase 12

Tools: `image.convert` L2 · `image.resize` L2 · `image.enhance` L2 · `image.remove_background` L2 · `image.upscale` L2 (P2) · `image.generate` L2 experimental.
Outputs never overwrite originals (suffix `-jarvis` or chosen folder).
**Covers:** FR-IMG-001…007.

**As implemented (Phase 12):**
- **`media/image.py` (Pillow):**
  - open with EXIF orientation applied (and reset to 1 on save, so a photo is never rotated twice);
  - the ICC profile is kept unless metadata is stripped;
  - format options: JPEG quality/progressive, WebP quality, PNG optimise; transparency becomes white for JPEG and BMP;
  - output is written to a temporary name and renamed;
  - 50 MP limit (also bounds Pillow's decompression-bomb check);
  - operations: resize (width/height/scale/longest side), rotate (clockwise), flip, crop, enhance (1 % auto-contrast, unsharp mask, median denoise; alpha kept), classic 2×/3×/4× enlarge (Lanczos + light unsharp; *not* AI);
  - naming: `<name>-jarvis.<ext>`, then `-jarvis-2` …; never overwrites.
- **`media/bg_removal.py`:**
  - ISNet ONNX session reused, 4 threads, one inference at a time;
  - DIS preprocessing (1024², mean 0.485/0.456/0.406, std 1);
  - min–max normalised mask, resized back, refined (snap > 0.95 / < 0.05, 0.6 px blur);
  - the mask becomes the alpha channel.
- **`integrations/comfyui.py`:** loopback only (`127.0.0.1:8188`). It detects ComfyUI, takes the first checkpoint, submits the standard text-to-image graph, polls the history and downloads the image. It never installs or starts ComfyUI.
- **Tools:**
  - `image.convert` (format, quality, strip metadata), `image.resize`, `image.transform` (rotate/flip/crop), `image.enhance`, `image.remove_background`, `image.upscale` (classic): L2, batch ≤ 500 with preview (planned output names), progress, cancel and pause, `cpu_heavy`; a broken file is skipped, not fatal;
  - outputs next to the originals require their folder to allow changes (precheck), or an output folder (write) is given;
  - `image.generate`: only when ComfyUI is detected. Otherwise the precheck explains honestly that local generation is not installed and that video is impossible on this hardware (SC-20).
  - Image understanding stays `image.describe` (Phase 10, FR-IMG-007).
- **UI:** no new page (as planned).
  - Image tool action cards show up to 4 result thumbnails; a click opens a before/after view with a slider and a checkerboard behind transparency; "Open folder".
  - Settings → Image tools: model status and Download, ComfyUI detection.

---

## M13 Audio & video (`jarvis.media.av`) — Phase 13

Tools: `media.probe` L1 · `media.convert` L2 · `media.trim` L2 · `media.extract_audio` L2 · `media.thumbnail` L2 · `media.concat` L2 · `media.transcribe` L2 · `media.subtitles` L2 · `media.summarize` L1 · `audio.normalize` L2 · `tts.to_file` L2.
FFmpeg progress via `-progress pipe:1 -nostats`.
**Covers:** FR-MED-001…008.

---

## M14 Orchestration (`jarvis.agents`) — Phase 14

```python
class Orchestrator:
    async def handle(self, request: UserRequest) -> AgentResult
class Agent:
    spec: AgentSpec
    async def run(self, req: AgentRequest, ctx: RunContext) -> AgentResult
class Planner: async def plan(self, goal: str, ctx: RunContext) -> Plan
```
Loop: decide → (plan approval) → step: tool call(s) → observe → verify → next; limits: `max_steps` (default 8), `max_tool_calls` (16), wall-clock (10 min), repeated-call detection.
**Implemented (Phase 14, ADR-037):**
- `agents/{registry,router,planner,base,orchestrator,verifier,limits,trace}.py` and `config/agents.toml` (9 agents).
- Chat turns are routed by `Orchestrator.decide()` and run in the chosen agent's scope.
- Multi-agent requests produce a plan card; `run_plan` / `step_action` / `cancel` drive the run.
- Traces are task events, viewed on the Agents page or from the plan card.
**Covers:** FR-ORC-001…007.

---

## M15 Background task manager (`jarvis.tasks`) — Phase 15

Adds: persistent queue, resource classes (`llm`, `cpu_heavy`, `io`, `browser`, `elevated`), priority, pause/resume protocol, checkpoint/resume, notifications, resource policy (battery/RAM), Tasks page.
**Covers:** FR-TSK-001…007.

---

## M16 Security hardening — Phase 16
Prompt-injection suite, emergency stop, license/dependency audit, audit verification UI, fuzzing of tool argument validation, threat-model review. **Covers:** FR-SEC-012, 015, 016.

## M17 Integration & E2E — Phase 17
Scenario tests SC-01…SC-20 (automated where feasible, scripted manual otherwise).

## M18 Packaging — Phase 18
**Covers:** FR-PKG-001…005.
