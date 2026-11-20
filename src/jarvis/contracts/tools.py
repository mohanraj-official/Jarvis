"""Tool contracts (docs/11 §1, §3). Normative: changes need an ADR and a CONTRACT_VERSION bump."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from jarvis.contracts.errors import ErrorInfo

TOOL_NAME = re.compile(r"^[a-z]+(\.[a-z_]+)+$")
ResourceClass = Literal["io", "cpu_heavy", "llm", "browser", "elevated"]
PathAccess = Literal["read", "write", "delete"]


class PermissionLevel(IntEnum):
    READ = 1  # L1
    NORMAL = 2  # L2
    ELEVATED = 3  # L3


class RiskFlag(StrEnum):
    DESTRUCTIVE = "destructive"  # deletes/overwrites/kills
    IRREVERSIBLE = "irreversible"  # cannot be undone by JARVIS
    NETWORK = "network"  # contacts a remote host
    EXTERNAL_COMMUNICATION = "external_communication"  # sends data/messages to others
    FINANCIAL = "financial"  # payments, purchases (always blocked for AI input)
    SENSITIVE_DATA = "sensitive_data"  # personal data leaving the tool boundary
    SYSTEM_CHANGE = "system_change"  # OS settings, installs, services


class TrustLevel(StrEnum):
    TRUSTED = "trusted"  # typed/spoken by the user, or produced by JARVIS code
    UNTRUSTED = "untrusted"  # web pages, documents, OCR, file contents, external tool output


class UntrustedContent(BaseModel):
    source: str
    text: str
    truncated: bool = False


class StrictModel(BaseModel):
    """Base for tool input models: unknown fields are an error, types are not coerced."""

    model_config = ConfigDict(extra="forbid", strict=True)


class ToolSpec(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    name: str
    title: str
    description: str = Field(max_length=400)
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    level: PermissionLevel
    risks: frozenset[RiskFlag] = frozenset()
    timeout_s: float = 30.0
    supports_preview: bool = False
    supports_cancel: bool = True
    undoable: bool = False
    batch: bool = False  # acts on many items at once (preview required)
    resource_class: ResourceClass = "io"
    capability: str | None = None
    llm_visible: bool = True
    # Input fields that are file-system paths, with the access they need. The executor
    # canonicalises and scope-checks them (PathGuard) and passes the canonical path to the tool.
    path_args: tuple[tuple[str, PathAccess], ...] = ()
    output_trust: TrustLevel = TrustLevel.TRUSTED  # UNTRUSTED if output carries external text
    # Argument whose value scopes grants ("Always allow launching VS Code" ≠ any app).
    scope_arg: str | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not TOOL_NAME.match(v):
            raise ValueError(f"tool name {v!r} must look like 'namespace.verb'")
        return v

    @field_validator("timeout_s")
    @classmethod
    def _timeout(cls, v: float) -> float:
        if not 0 < v <= 7200:
            raise ValueError("timeout_s must be > 0 and at most 2 hours")
        return v

    @property
    def namespace(self) -> str:
        return self.name.split(".", 1)[0]


class PreviewItem(BaseModel):
    action: str
    source: str | None = None
    target: str | None = None
    size: int | None = None
    warning: str | None = None


class ActionPreview(BaseModel):
    summary: str
    items: list[PreviewItem] = []
    reversible: bool = True
    estimated_duration_s: float | None = None


def _no_progress(_fraction: float | None, _message: str | None) -> None:
    return None


@dataclass
class ExecutionContext:
    """Who is asking and why. Built by the caller; the executor fills ``call_id``."""

    agent_id: str = "user"  # "user" when invoked from the UI directly
    origin: TrustLevel = TrustLevel.TRUSTED  # TRUSTED only when traceable to the user
    session_id: str = ""
    conversation_id: str | None = None
    task_id: str | None = None
    user_intent: str | None = None
    untrusted_sources: list[str] = field(default_factory=list)
    call_id: str = ""
    cancel: Any = None  # jarvis.tasks.cancel.CancelToken (contracts may not import tasks)
    progress: Callable[[float | None, str | None], None] = _no_progress
    pause_point: Callable[[], Awaitable[None]] | None = None  # batches await it between items
    # Agent scope (Phase 14, docs/11 §4.2): set by the orchestrator; the executor refuses tools
    # outside it, whatever the policy says.
    allowed_tools: frozenset[str] | None = None
    max_level: PermissionLevel | None = None


class ToolCall(BaseModel):
    call_id: str = ""
    tool: str
    args: dict[str, Any] = {}
    rationale: str | None = None  # the model's stated reason: displayed, never trusted


ToolStatus = Literal["ok", "error", "denied", "cancelled", "timeout"]
CallDecision = Literal[
    "auto_allowed", "approved", "denied_policy", "rejected_user", "timed_out_approval"
]


class ToolResult(BaseModel):
    call_id: str
    tool: str
    status: ToolStatus
    output: dict[str, Any] | None = None
    error: ErrorInfo | None = None
    trust: TrustLevel = TrustLevel.TRUSTED
    decision: CallDecision | None = None
    audit_seq: int = 0
    duration_ms: int = 0
    truncated: bool = False


class ToolCallSummary(BaseModel):
    """Payload of ``tool.started`` / ``tool.completed`` and a row of the Activity page."""

    call_id: str
    tool: str
    title: str
    agent_id: str
    level: PermissionLevel
    status: ToolStatus | Literal["running"]
    decision: CallDecision | None = None
    error_code: str | None = None
    error: str | None = None
    duration_ms: int | None = None
    conversation_id: str | None = None
    undo_id: str | None = None
    inputs: list[str] = []  # image tools: source files (thumbnails / before-after)
    outputs: list[str] = []  # files the call created
    meta: list[str] = []  # one line per output (media: duration, size, codec)
