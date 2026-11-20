"""Agent contracts (docs/11 §4). Normative: changes need an ADR and a CONTRACT_VERSION bump.

Refinements against docs/11 §4 (ADR-037):
- ``PlanStep.success_check`` is a small closed vocabulary (``SuccessCheck``) so most checks are
  deterministic; ``"llm"`` is the last resort.
- ``AgentSpec.capability`` names the capability the agent needs (disabled while it is not
  usable); ``allowed_tools`` are globs over registered tool names.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from jarvis.contracts.errors import ErrorInfo
from jarvis.contracts.tools import PermissionLevel, ToolCall, ToolResult, TrustLevel

AGENT_ID = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
ModelProfile = Literal["fast", "balanced", "quality", "vision"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentSpec(_Strict):
    """One agent from ``config/agents.toml``."""

    id: str
    name: str
    description: str = Field(max_length=300)  # used by the router and the planner
    system_prompt: str  # file name under src/jarvis/agents/prompts/
    allowed_tools: list[str]  # glob patterns, e.g. ["fs.*", "apps.launch"]
    max_level: PermissionLevel = PermissionLevel.NORMAL
    model_profile: ModelProfile = "balanced"
    capability: str | None = None  # agent is disabled while this capability is not usable
    routes: list[str] = []  # keyword-router groups (agents/router.py) that select this agent
    max_steps: int = Field(default=8, ge=1, le=20)
    max_tool_calls: int = Field(default=16, ge=1, le=50)
    wall_clock_s: int = Field(default=600, ge=10, le=7200)
    enabled: bool = True

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not AGENT_ID.match(v):
            raise ValueError(f"agent id {v!r} must be lower-case letters, digits and _")
        return v


class ContextItem(_Strict):
    kind: Literal["memory", "attachment", "step_result", "artifact", "note"]
    text: str
    trust: TrustLevel = TrustLevel.TRUSTED
    source: str | None = None


class AgentRequest(_Strict):
    goal: str
    origin: TrustLevel = TrustLevel.TRUSTED
    conversation_id: str | None = None
    parent_task_id: str | None = None
    context: list[ContextItem] = []
    constraints: dict[str, Any] = {}


class Verification(_Strict):
    ok: bool
    method: Literal[
        "tool_ok", "file_exists", "url_contains", "tests_passed", "answer_nonempty", "llm", "none"
    ]
    detail: str = ""


class AgentStep(_Strict):
    index: int
    thought_summary: str | None = None  # short and user-displayable; no hidden reasoning stored
    tool_calls: list[ToolCall] = []
    results: list[ToolResult] = []
    verification: Verification | None = None


class Artifact(_Strict):
    kind: Literal["file", "url", "diff", "text"]
    value: str
    title: str | None = None


AgentStatus = Literal["succeeded", "failed", "cancelled", "needs_user", "limit_reached"]


class AgentResult(_Strict):
    agent_id: str
    status: AgentStatus
    answer: str | None = None
    artifacts: list[Artifact] = []
    steps: list[AgentStep] = []
    error: ErrorInfo | None = None


class SuccessCheck(_Strict):
    """How a plan step is verified. Deterministic kinds first; ``llm`` only as a last resort."""

    kind: Literal[
        "tool_ok", "file_exists", "url_contains", "tests_passed", "answer_nonempty", "llm"
    ] = "tool_ok"
    value: str = ""  # tool name, path, URL fragment, or the question for the llm check


class PlanStep(_Strict):
    id: str = Field(pattern=r"^s[0-9]{1,2}$")
    description: str = Field(min_length=3, max_length=300)
    agent_id: str
    expected_tools: list[str] = []
    success_check: SuccessCheck = Field(default_factory=SuccessCheck)


class Plan(_Strict):
    goal: str = Field(max_length=500)
    steps: list[PlanStep] = Field(min_length=1, max_length=8)
    requires_approval: bool = True


class Decision(_Strict):
    """Structured output of the LLM router (docs/11 §4.1)."""

    kind: Literal["answer", "tool_calls", "delegate", "plan", "ask_user"]
    answer: str | None = None
    tool_calls: list[ToolCall] = []
    delegate_to: str | None = None
    plan: Plan | None = None
    question: str | None = None
