# 11 — Agent and Tool Contracts

All contracts are pydantic v2 models in `src/jarvis/contracts/`. This document is normative: code must match it, and changes require an ADR entry plus a contract-version bump (`CONTRACT_VERSION` in `contracts/__init__.py`).

## 1. Common types

```python
class PermissionLevel(IntEnum):
    READ = 1  # L1
    NORMAL = 2  # L2
    ELEVATED = 3  # L3


class RiskFlag(StrEnum):
    DESTRUCTIVE = "destructive"  # deletes/overwrites/kills
    IRREVERSIBLE = "irreversible"  # cannot be undone by JARVIS
    NETWORK = "network"  # contacts a remote host
    EXTERNAL_COMMUNICATION = (
        "external_communication"  # sends data/messages to others (submit, push, email)
    )
    FINANCIAL = "financial"  # payments, purchases (always blocked for AI input)
    SENSITIVE_DATA = "sensitive_data"  # personal data leaving the tool boundary
    SYSTEM_CHANGE = "system_change"  # OS settings, installs, services


class TrustLevel(StrEnum):
    TRUSTED = "trusted"  # typed/spoken by the user, or produced by JARVIS code
    UNTRUSTED = (
        "untrusted"  # web pages, documents, OCR, file contents, tool outputs with external text
    )


class UntrustedContent(BaseModel):
    source: str  # URL, file path, "ocr:screen", ...
    text: str
    truncated: bool = False
```

## 2. Errors

```python
class ErrorCode(StrEnum):
    VALIDATION = "E_VALIDATION"  # bad arguments / schema
    PERMISSION_DENIED = "E_PERMISSION_DENIED"  # policy denied
    USER_REJECTED = "E_USER_REJECTED"  # user said no / approval timeout
    POLICY_VIOLATION = "E_POLICY_VIOLATION"  # forbidden category (e.g. financial field)
    NOT_FOUND = "E_NOT_FOUND"
    CONFLICT = "E_CONFLICT"  # target exists, state changed
    TIMEOUT = "E_TIMEOUT"
    CANCELLED = "E_CANCELLED"
    UNAVAILABLE = "E_UNAVAILABLE"  # dependency missing/offline (Ollama, FFmpeg, Edge…)
    RESOURCE_LIMIT = "E_RESOURCE_LIMIT"  # size/count/RAM/battery limits
    EXTERNAL = "E_EXTERNAL"  # external process/tool returned failure
    INTERNAL = "E_INTERNAL"  # bug — logged with traceback id


class ErrorInfo(BaseModel):
    code: ErrorCode
    message: str  # user-readable, no secrets
    retryable: bool = False
    hint: str | None = None  # what the user can do
    details: dict = {}  # machine-readable, redacted
    trace_id: str | None = None
```
Rule: tools raise `ToolError(ErrorInfo)`; any other exception is converted by the executor into `E_INTERNAL` with a `trace_id` referencing the log.

## 3. Tool contract

```python
class ToolSpec(BaseModel):
    name: str  # "<namespace>.<verb>", e.g. "fs.move"; ^[a-z]+(\.[a-z_]+)+$
    title: str  # human label for approval dialogs
    description: str  # shown to the LLM; ≤ 400 chars, states limits
    input_model: type[BaseModel]  # strict (extra="forbid")
    output_model: type[BaseModel]
    level: PermissionLevel
    risks: frozenset[RiskFlag] = frozenset()
    timeout_s: float = 30
    supports_preview: bool = False  # required True if DESTRUCTIVE or batch
    supports_cancel: bool = True
    undoable: bool = False
    resource_class: Literal["io", "cpu_heavy", "llm", "browser", "elevated"] = "io"
    capability: str | None = None  # capability id that must be available (e.g. "ffmpeg")
    llm_visible: bool = True  # False for UI-only tools


class Tool(Protocol):
    spec: ToolSpec

    async def preview(self, args: BaseModel, ctx: ExecutionContext) -> ActionPreview: ...
    async def run(self, args: BaseModel, ctx: ExecutionContext) -> BaseModel: ...
    async def undo(self, journal: dict, ctx: ExecutionContext) -> None: ...  # if undoable


class ExecutionContext(BaseModel):
    call_id: str
    task_id: str | None
    conversation_id: str | None
    agent_id: str  # "user" when invoked from UI directly
    origin: TrustLevel  # TRUSTED only when traceable to a user instruction
    user_intent: str | None  # the user's original request text (for approval display)
    cancel: CancelToken  # also asyncio cancellation
    progress: Callable[[float | None, str | None], None]
    session_id: str


class ToolCall(BaseModel):
    call_id: str
    tool: str
    args: dict
    rationale: str | None = None  # LLM's stated reason (displayed, never trusted)


class ToolResult(BaseModel):
    call_id: str
    tool: str
    status: Literal["ok", "error", "denied", "cancelled", "timeout"]
    output: dict | None = None  # output_model.model_dump()
    error: ErrorInfo | None = None
    trust: TrustLevel  # UNTRUSTED if output contains external text
    audit_seq: int
    duration_ms: int


class ActionPreview(BaseModel):
    summary: str  # "Move 37 files into 5 folders"
    items: list[PreviewItem]  # each: action, source, target, size, warning
    reversible: bool
    estimated_duration_s: float | None = None
```

### 3.1 Executor pipeline (normative order)
1. Lookup tool → unknown → `E_VALIDATION`.
2. Capability check → `E_UNAVAILABLE`.
3. Validate args against `input_model` (strict) → `E_VALIDATION`.
4. `PermissionManager.evaluate()` → `deny` → `E_PERMISSION_DENIED` / `E_POLICY_VIOLATION`.
5. If `ask`: build preview (if supported) → `ApprovalService.request()` → reject/timeout → `E_USER_REJECTED`.
6. Acquire resource slot (TaskManager) → run with `asyncio.timeout(spec.timeout_s)` → `E_TIMEOUT` / `E_CANCELLED`.
7. Validate output against `output_model`; truncate to `max_output_bytes` (default 64 KB to LLM).
8. Redact secrets; write `tool_calls` row and audit entry; publish `tool.completed`.

### 3.2 Naming and namespaces
`fs`, `apps`, `procs`, `sys`, `cmd`, `uia`, `elevated`, `web`, `memory`, `screen`, `image`, `media`, `audio`, `tts`, `dev`, `git`, `github`, `task`. Full list per module in [09](09_MODULE_SPECIFICATIONS.md).

## 4. Agent contract

```python
class AgentSpec(BaseModel):  # loaded from config/agents.toml
    id: str  # "main", "research", "system", "browser", "coding", "files", "memory", "voice", "vision", "creative"
    name: str
    description: str  # used by the router
    system_prompt: str  # path under src/jarvis/agents/prompts/
    allowed_tools: list[str]  # glob patterns, e.g. ["fs.*", "apps.launch"]
    max_level: PermissionLevel
    model_profile: Literal["fast", "balanced", "quality", "vision"]
    max_steps: int = 8
    max_tool_calls: int = 16
    wall_clock_s: int = 600
    enabled: bool = True


class AgentRequest(BaseModel):
    goal: str
    origin: TrustLevel
    conversation_id: str | None
    parent_task_id: str | None
    context: list[ContextItem] = []  # memory hits, attachments (each with trust level)
    constraints: dict = {}  # e.g. {"workspace_id": "..."}


class AgentStep(BaseModel):
    index: int
    thought_summary: (
        str | None
    )  # short, user-displayable; no hidden chain-of-thought storage required
    tool_calls: list[ToolCall]
    results: list[ToolResult]
    verification: Verification | None


class AgentResult(BaseModel):
    agent_id: str
    status: Literal["succeeded", "failed", "cancelled", "needs_user", "limit_reached"]
    answer: str | None
    artifacts: list[Artifact] = []  # files created, URLs, diffs
    steps: list[AgentStep]
    error: ErrorInfo | None = None
```

### 4.1 LLM decision schema (structured output)
```python
class Decision(BaseModel):
    kind: Literal["answer", "tool_calls", "delegate", "plan", "ask_user"]
    answer: str | None = None
    tool_calls: list[ToolCall] = []
    delegate_to: str | None = None
    plan: Plan | None = None
    question: str | None = None


class Plan(BaseModel):
    goal: str
    steps: list[PlanStep]  # each: id, description, agent_id, expected_tools, success_check
    requires_approval: bool
```

### 4.1a Refinements implemented in Phase 14 (ADR-037, CONTRACT_VERSION 0.3.0)
- Code: `src/jarvis/contracts/agents.py`.
- `AgentSpec` adds `capability` (the agent is off while it is unusable) and `routes` (the keyword-router groups that select it).
- `PlanStep.success_check` is a `SuccessCheck`: `tool_ok`, `file_exists`, `url_contains`, `tests_passed`, `answer_nonempty`, or `llm` as the last resort.
- `PlanStep` carries no tool calls or arguments; a plan has at most 8 steps (the planner asks for at most 6).
- The chat's main assistant keeps native tool calling (answer = text, tool_calls = tool calls). The optional LLM router uses `RouteDecision` (the `kind` / `delegate_to` / `question` part of `Decision`).
- `ExecutionContext` adds `allowed_tools` and `max_level`. The executor refuses calls outside them before the policy is consulted (`E_POLICY_VIOLATION`).

### 4.2 Effective permissions
`effective_tools = agent.allowed_tools ∩ user_policy_allowed ∩ capability_available`; effective max level = `min(agent.max_level, policy.max_level_for_origin)`. An agent can never grant itself or another agent more permissions; delegation passes the **lower** of the two contexts.

### 4.3 Untrusted-content rule
If `ctx.origin == UNTRUSTED` (the tool call was proposed while the most recent new information came from untrusted content and the user's request did not explicitly cover that action), then any tool with level ≥ L2 or any risk flag is forced to `ask`, and the approval dialog shows the source of the untrusted content. See [12](12_PERMISSION_AND_SECURITY.md) §6.

## 5. Events (topics)

| Topic | Payload model | Producer |
|---|---|---|
| `app.state` | `AppState(state, detail)` | runtime |
| `capability.changed` | `Capability(id, status, detail)` | capability registry |
| `settings.changed` | `SettingsChanged(keys)` | settings |
| `task.created/updated/finished` | `TaskSnapshot` | TaskManager |
| `chat.message.created/completed`, `chat.token`, `chat.error` | chat models | ConversationService |
| `model.status`, `model.download.progress` | model models | ModelManager |
| `approval.requested/resolved` | `ApprovalRequest` / `ApprovalDecision` | ApprovalService |
| `tool.started/completed` | `ToolCallSummary` | ToolExecutor |
| `voice.state`, `voice.level`, `voice.transcript` | voice models | VoiceService |
| `notify` | `Notification(level, title, body, action)` | any service |

## 6. Approval contract
```python
class ApprovalRequest(BaseModel):
    id: str
    call_id: str
    tool: str
    title: str
    level: PermissionLevel
    risks: set[RiskFlag]
    user_intent: str | None
    rationale: str | None
    preview: ActionPreview | None
    untrusted_sources: list[str] = []
    allowed_decisions: list[Literal["allow_once", "allow_session", "allow_always", "deny"]]
    expires_at: datetime


class ApprovalDecision(BaseModel):
    id: str
    decision: Literal["allow_once", "allow_session", "allow_always", "deny", "timeout"]
    decided_at: datetime
```
`allow_always` is offered only for L1/L2 tools with no DESTRUCTIVE, IRREVERSIBLE, EXTERNAL_COMMUNICATION, FINANCIAL or SYSTEM_CHANGE risk.

## 7. Contract tests
- Every registered tool: spec validity, `input_model` strictness, preview present when required, timeout set, name unique.
- Provider contract suite (fake + Ollama when available).
- Agent spec validation and permission intersection tests.

## 8. Implementation notes (Phase 5, CONTRACT_VERSION 0.2.0)
Additions and clarifications over §1–§6, as implemented in `contracts/tools.py`, `contracts/approvals.py` and `contracts/policy.py`:
- **`StrictModel`:** a base for tool input models (`extra="forbid"`, `strict=True`), so `"123"` is not silently turned into a number. Registration refuses an input model that allows extra fields.
- **New `ToolSpec` fields:**
  - `path_args: tuple[(field, "read"|"write"|"delete"), …]`: the executor canonicalises and scope-checks these fields and passes the canonical path to the tool.
  - `output_trust`: `UNTRUSTED` for tools whose output carries external text (`fs.read_text`).
  - `batch`: a batch tool must support preview, like a destructive one.
- **`ExecutionContext`** is a dataclass, not a pydantic model, because it carries a cancel token and a progress callback. It adds `untrusted_sources` (shown in approvals); `call_id` is filled by the executor.
- **`ToolResult`** adds `decision` (`auto_allowed | approved | denied_policy | rejected_user | timed_out_approval`) and `truncated`. `ToolCallSummary` is the payload of `tool.started` / `tool.completed`.
- **`ApprovalRequest`:**
  - adds `args_summary` (redacted arguments plus a `why` line), `requested_at`, and `default_decision`, which is always `deny`: Enter never approves;
  - `risks` is a list (stable JSON order).
- **`PolicyDecision`** is `{effect: allow|ask|deny, reasons, allowed_decisions, deny_code, grant_id}`. The decision function is `PermissionManager.decide()` (§3.1 step 4 calls it `evaluate`).
- **`ToolError`** is an alias of `JarvisError`.
