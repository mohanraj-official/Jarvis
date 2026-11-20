"""Tool loop shared by chat turns and agent runs (prompt 06 §8.9, Phase 14).

Phase 14 adds the agent scope (allowlist and level, enforced again by the executor), loop
detection (same call 3×, no progress for 3 steps), retries of retryable errors (≤ 2 per call)
and trace events. The orchestrator decides which agent's scope applies.

ConversationService streams each model step; when the model asks for tools, this loop runs
them through the ToolExecutor (validation, policy, approval, audit; no shortcuts) and returns
the results for the next step. Limits per turn: 6 model steps and 12 tool calls.

Native tool calling (Ollama ``tools``) is used instead of the ``Decision`` JSON schema of
docs/11 §4.1: answer = text, tool_calls = tool calls, ask_user = a question in the text. Same
outcomes, fewer tokens, and the model was trained for it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.agents.limits import MAX_RETRIES, LoopDetector
from jarvis.agents.router import route
from jarvis.agents.trace import Trace
from jarvis.chat.attachments import wrap_untrusted
from jarvis.contracts.errors import ErrorCode, ErrorInfo
from jarvis.contracts.llm import ChatMessage, ToolFunctionCall
from jarvis.contracts.tools import (
    ExecutionContext,
    PermissionLevel,
    ToolCall,
    ToolResult,
    ToolSpec,
    TrustLevel,
)
from jarvis.security import injection_guard as guard
from jarvis.security.origin import TurnOrigin

PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "system_tools.md"
MAX_STEPS = 6
MAX_CALLS = 12
RESULT_CHARS = 6000
ACCESS_WORDS = {"read": "read only", "read_write": "read and change"}


def _compact(schema: Any, defs: dict[str, Any] | None = None) -> Any:
    """JSON schema without titles, defaults and $refs: same meaning, fewer tokens."""
    defs = (
        defs if defs is not None else (schema.get("$defs", {}) if isinstance(schema, dict) else {})
    )
    if isinstance(schema, dict):
        if "$ref" in schema:
            return _compact(defs[schema["$ref"].split("/")[-1]], defs)
        return {
            k: _compact(v, defs)
            for k, v in schema.items()
            if k not in ("title", "$defs", "additionalProperties", "default")
        }
    if isinstance(schema, list):
        return [_compact(x, defs) for x in schema]
    return schema


def tool_schema(spec: ToolSpec) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": _compact(spec.input_model.model_json_schema()),
        },
    }


@dataclass
class TurnState:
    """Per-run bookkeeping: trust origin, scope, limits, loop detection, the actions shown in
    the chat, and the trace."""

    user_text: str
    origin: TurnOrigin = field(default_factory=TurnOrigin)
    steps: int = 0
    calls: int = 0
    actions: list[dict[str, Any]] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)  # web pages consulted (SC-06)
    agent_id: str = "main"
    allowed_tools: frozenset[str] | None = None
    max_level: PermissionLevel | None = None
    max_steps: int = MAX_STEPS
    max_calls: int = MAX_CALLS
    loops: LoopDetector = field(default_factory=LoopDetector)
    trace: Trace = field(default_factory=Trace)
    step_progress: bool = False  # this step produced a new successful call
    calls_made: list[ToolCall] = field(default_factory=list)
    results: list[ToolResult] = field(default_factory=list)

    @property
    def calls_left(self) -> int:
        return self.max_calls - self.calls

    def end_step(self) -> None:
        self.steps += 1
        self.loops.end_step(self.step_progress)
        self.step_progress = False

    @property
    def stop_reason(self) -> str | None:
        if self.loops.stuck:
            return self.loops.reason
        if self.steps >= self.max_steps:
            return f"{self.max_steps} steps"
        if self.calls_left <= 0:
            return f"{self.max_calls} tool calls"
        return None


class ToolLoop:
    def __init__(self, executor, registry, security) -> None:
        self.executor = executor
        self.registry = registry
        self.security = security

    # -- what the model is offered --------------------------------------------------------------
    def select(self, user_text: str) -> list[ToolSpec]:
        available = {
            s.name
            for s in self.registry.specs(llm_visible_only=True)
            if (rule := self.security.loaded.rule_for(s.name)) is not None
            and rule[1].default != "deny"
        }
        _groups, names = route(user_text, available)
        return [self.registry.get(n).spec for n in names]

    async def system_note(self) -> ChatMessage:
        locations = await self.security.workspaces()
        where = (
            "; ".join(f"{w.label} = {w.path} ({ACCESS_WORDS[w.access]})" for w in locations)
            or "none authorised yet (JARVIS will ask)"
        )
        text = PROMPT_FILE.read_text(encoding="utf-8").format(locations=where)
        return ChatMessage(role="system", content=text)

    # -- running calls ----------------------------------------------------------------------------
    async def execute_call(
        self, tc: ToolFunctionCall, state: TurnState, cid: str | None, task_id: str | None
    ) -> ToolResult:
        state.calls += 1
        args = dict(tc.arguments)
        if state.loops.would_repeat(tc.name, args):
            state.loops.record_call(tc.name, args)
            state.trace.add("limit", agent=state.agent_id, reason=state.loops.reason)
            return ToolResult(call_id="", tool=tc.name, status="error", error=ErrorInfo(
                code=ErrorCode.RESOURCE_LIMIT,
                message=f"Stopped: {tc.name} was already called twice with the same arguments.",
            ))  # fmt: skip
        new = state.loops.record_call(tc.name, args)
        state.trace.add("tool.call", agent=state.agent_id, tool=tc.name, args=args)
        edge = state.origin.record_call(tc.name)
        if edge is not None:  # proposed after untrusted content: asked, with these sources
            state.trace.add("provenance", agent=state.agent_id, tool=tc.name, sources=edge["from"])
        for attempt in range(MAX_RETRIES + 1):
            ctx = ExecutionContext(
                agent_id="assistant" if state.agent_id == "main" else state.agent_id,
                origin=state.origin.level,
                conversation_id=cid,
                task_id=task_id,
                user_intent=state.user_text[:500],
                untrusted_sources=list(state.origin.sources),
                allowed_tools=state.allowed_tools,
                max_level=state.max_level,
            )
            result = await self.executor.execute(ToolCall(tool=tc.name, args=args), ctx)
            retry = (result.status in ("error", "timeout") and result.error is not None
                     and result.error.retryable and attempt < MAX_RETRIES)  # fmt: skip
            if not retry:
                break
            state.trace.add("retry", agent=state.agent_id, tool=tc.name, attempt=attempt + 1,
                            error=result.error.message if result.error else "")  # fmt: skip
        state.trace.add("tool.result", agent=state.agent_id, tool=tc.name, status=result.status,
                        decision=result.decision, error=result.error.message if result.error else None)  # fmt: skip
        if result.status == "ok" and new:
            state.step_progress = True
        state.calls_made.append(ToolCall(call_id=result.call_id, tool=tc.name, args=args))
        state.results.append(result)
        if result.trust is TrustLevel.UNTRUSTED:
            source = self._source(tc)
            found = (
                guard.signals(json.dumps(result.output, ensure_ascii=False, default=str))
                if result.output
                else []
            )
            if found:  # shown in approvals: "web.read https://… (looks like instructions: …)"
                source += f" (looks like instructions to an AI: {', '.join(found)})"
                state.trace.add(
                    "limit",
                    agent=state.agent_id,
                    reason=f"injection-like text from {tc.name}: {', '.join(found)}",
                )
            state.origin.saw(result, source)
        self._note_sources(tc, result, state)
        spec = self.registry.get(tc.name)
        state.actions.append(
            {
                "call_id": result.call_id,
                "tool": tc.name,
                "title": spec.spec.title if spec else tc.name,
                "status": result.status,
                "decision": result.decision,
                "error": result.error.message if result.error else None,
                "undo_id": (result.output or {}).get("undo_id"),
                "inputs": _inputs(tc.arguments),
                "outputs": [str(x) for x in ((result.output or {}).get("outputs") or [])[:8]],
                "meta": [str(x) for x in ((result.output or {}).get("meta") or [])[:8]],
            }
        )
        return result

    @staticmethod
    def _note_sources(tc: ToolFunctionCall, result: ToolResult, state: TurnState) -> None:
        if result.status != "ok" or not tc.name.startswith("web.") or not result.output:
            return
        urls = []
        if tc.name == "web.search":
            urls = [r["url"] for r in result.output.get("results", [])[:3]]
        elif result.output.get("url"):
            urls = [result.output["url"]]
        for u in urls:
            if u not in state.sources:
                state.sources.append(u)

    @staticmethod
    def sources_footer(state: TurnState, content: str) -> str:
        """Pages consulted, appended when a web answer cites none itself (SC-06)."""
        if not state.sources or "http" in content:
            return ""
        return "\n\n**Pages consulted:** " + " · ".join(state.sources[:5])

    @staticmethod
    def _source(tc: ToolFunctionCall) -> str:
        a = tc.arguments
        detail = a.get("path") or a.get("url") or a.get("app") or a.get("template") or ""
        return f"{tc.name} {detail}".strip()[:300]

    @staticmethod
    def result_message(tc: ToolFunctionCall, result: ToolResult) -> ChatMessage:
        if result.status == "ok":
            body = json.dumps(result.output, ensure_ascii=False, default=str)[:RESULT_CHARS]
            if result.truncated or len(body) >= RESULT_CHARS:
                body += " [output shortened]"
            if result.trust is TrustLevel.UNTRUSTED:
                body = wrap_untrusted(tc.name, body, False, kind_of(tc.name))
        else:
            err = result.error
            body = json.dumps(
                {
                    "status": result.status,
                    "error": err.message if err else result.status,
                    "hint": err.hint if err else None,
                },
                ensure_ascii=False,
            )
        return ChatMessage(role="tool", tool_name=tc.name, content=body)

    @staticmethod
    def skipped_message(tc: ToolFunctionCall) -> ChatMessage:
        return ChatMessage(
            role="tool",
            tool_name=tc.name,
            content='{"status": "skipped", "error": "tool call limit reached"}',
        )

    @staticmethod
    def limit_message(state: TurnState) -> ChatMessage:
        why = state.stop_reason or f"{state.max_steps} steps / {state.max_calls} calls"
        return ChatMessage(
            role="system",
            content=f"Tool limit reached ({why}). Answer now with what you have and say what is "
            "left undone.",
        )


def _inputs(arguments: dict) -> list[str]:
    """Source files of a tool call (``paths`` list or a single ``path``) for result previews."""
    paths = arguments.get("paths")
    if isinstance(paths, list):
        return [str(x) for x in paths[:8]]
    path = arguments.get("path")
    return [path] if isinstance(path, str) else []


def kind_of(tool: str) -> str:
    """How the model is told what an untrusted block is."""
    if tool.startswith("web."):
        return "web"
    if tool in ("screen.ocr", "screen.what_is_here", "uia.list_windows", "uia.inspect"):
        return "ocr"
    if tool == "image.describe":
        return "image"
    if tool.startswith("media."):
        return "transcript"
    if tool.startswith(("fs.", "dev.", "git.")):
        return "file"
    if tool == "memory.search":
        return "document"
    return "tool"
