"""An agent run (M14 ``Agent.run``): one agent works on one goal with its own prompt, its own
tool scope and limits, until it answers, hits a limit, or is cancelled.

Used for plan steps (the chat's main assistant streams through ConversationService with the
same ``ToolLoop`` and ``TurnState``). Tool calls go through the ToolExecutor only.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from jarvis.agents.registry import PROMPTS, AgentRegistry
from jarvis.agents.single_loop import ACCESS_WORDS, ToolLoop, TurnState, tool_schema
from jarvis.agents.trace import Trace, short
from jarvis.chat.attachments import wrap_untrusted
from jarvis.contracts.agents import AgentRequest, AgentResult, AgentStep, Artifact
from jarvis.contracts.errors import ErrorCode, ErrorInfo, JarvisError
from jarvis.contracts.llm import ChatMessage
from jarvis.contracts.tools import PermissionLevel, TrustLevel
from jarvis.security.origin import TurnOrigin

MAX_DEPTH = 2  # main → specialist → specialist


@dataclass
class RunContext:
    """Who runs, inside which task, with which ceiling (docs/11 §4.2)."""

    task_ctx: Any = None  # TaskContext of the step (cancel, progress, events)
    trace: Trace = field(default_factory=Trace)
    depth: int = 1
    caller_tools: set[str] | None = None  # the caller's effective tools (delegation ceiling)
    caller_level: PermissionLevel | None = None

    @property
    def task_id(self) -> str | None:
        return getattr(self.task_ctx, "task_id", None)


def artifacts_of(state: TurnState) -> list[Artifact]:
    out: list[Artifact] = []
    for call, res in zip(state.calls_made, state.results, strict=False):
        o = res.output or {}
        if res.status != "ok":
            continue
        for p in (o.get("outputs") or [])[:8]:
            out.append(Artifact(kind="file", value=str(p)))
        for key in ("path", "created", "dest", "target"):
            v = o.get(key)
            if isinstance(v, str) and len(v) < 500 and (":\\" in v or v.startswith("/")):
                out.append(Artifact(kind="file", value=v))
        if call.tool.startswith("web.") and isinstance(o.get("url"), str):
            out.append(Artifact(kind="url", value=o["url"], title=o.get("title")))
    seen: set[str] = set()
    return [a for a in out if not (a.value in seen or seen.add(a.value))]


class Agent:
    def __init__(
        self, agent_id: str, registry: AgentRegistry, loop: ToolLoop, models, security
    ) -> None:
        self.id = agent_id
        self.registry = registry
        self.loop = loop
        self.models = models
        self.security = security
        self.last_state: TurnState | None = None

    @property
    def spec(self):
        return self.registry.specs[self.id]

    async def _system(self) -> ChatMessage:
        locations = await self.security.workspaces() if self.security is not None else []
        where = (
            "; ".join(f"{w.label} = {w.path} ({ACCESS_WORDS[w.access]})" for w in locations)
            or "none authorised yet"
        )
        text = (PROMPTS / self.spec.system_prompt).read_text(encoding="utf-8")
        return ChatMessage(role="system", content=text.format(name=self.spec.name, locations=where))

    def scope(self, ctx: RunContext) -> tuple[frozenset[str], PermissionLevel]:
        if ctx.depth > MAX_DEPTH:
            raise JarvisError.of(
                ErrorCode.POLICY_VIOLATION,
                f"Delegation deeper than {MAX_DEPTH} levels is not allowed.",
            )
        level = (
            self.spec.max_level
            if ctx.caller_level is None
            else PermissionLevel(min(self.spec.max_level, ctx.caller_level))
        )
        tools = set(self.registry.effective_tools(self.id, level))
        if ctx.caller_tools is not None:
            tools &= ctx.caller_tools  # never more than the caller
        return frozenset(tools), level

    async def run(self, req: AgentRequest, ctx: RunContext) -> AgentResult:
        spec = self.spec
        allowed, level = self.scope(ctx)
        origin = TurnOrigin()
        if req.origin is TrustLevel.UNTRUSTED:  # earlier steps read untrusted content
            origin.saw_content("results of an earlier step")
        trace = ctx.trace
        state = TurnState(req.goal, origin=origin, agent_id=self.id, allowed_tools=allowed, max_level=level,
                          max_steps=spec.max_steps, max_calls=spec.max_tool_calls, trace=trace)  # fmt: skip
        schemas = [
            tool_schema(self.loop.registry.get(n).spec)
            for n in sorted(allowed)
            if self.loop.registry.get(n)
        ]
        context = "\n".join(
            wrap_untrusted(c.source or c.kind, c.text, False, "step") if c.trust is TrustLevel.UNTRUSTED else c.text
            for c in req.context
        )  # fmt: skip
        user = req.goal if not context else f"{req.goal}\n\nFrom earlier steps:\n{context}"
        messages = [await self._system(), ChatMessage(role="user", content=user)]
        steps: list[AgentStep] = []
        answer = ""
        status = "succeeded"
        error: ErrorInfo | None = None
        try:
            async with asyncio.timeout(spec.wall_clock_s):
                while True:
                    resp = await self.models.chat(spec.model_profile, messages, tools=schemas,
                                                  options={"temperature": 0.2, "num_predict": 700})  # fmt: skip
                    msg = resp.message
                    answer = (msg.content or "").strip()
                    if not msg.tool_calls or not schemas:
                        break
                    messages.append(
                        ChatMessage(
                            role="assistant", content=msg.content or "", tool_calls=msg.tool_calls
                        )
                    )
                    first = len(state.calls_made)
                    for tc in msg.tool_calls:
                        if state.calls_left <= 0:
                            messages.append(ToolLoop.skipped_message(tc))
                            continue
                        if ctx.task_ctx is not None:
                            ctx.task_ctx.progress(None, f"{spec.name}: {tc.name}")
                        result = await self.loop.execute_call(
                            tc, state, req.conversation_id, ctx.task_id
                        )
                        messages.append(ToolLoop.result_message(tc, result))
                    steps.append(AgentStep(index=len(steps) + 1, thought_summary=short(msg.content, 200) or None,
                                           tool_calls=state.calls_made[first:], results=state.results[first:]))  # fmt: skip
                    state.end_step()
                    if state.stop_reason:
                        trace.add("limit", agent=self.id, reason=state.stop_reason)
                        messages.append(ToolLoop.limit_message(state))
                        resp = await self.models.chat(
                            spec.model_profile, messages, options={"num_predict": 300}
                        )
                        answer = (resp.message.content or "").strip()
                        status = "limit_reached"
                        error = ErrorInfo(
                            code=ErrorCode.RESOURCE_LIMIT,
                            message=f"Stopped after {state.stop_reason}.",
                        )
                        break
        except TimeoutError:
            status = "limit_reached"
            error = ErrorInfo(
                code=ErrorCode.TIMEOUT,
                message=f"{spec.name} took longer than {spec.wall_clock_s} s.",
            )
            trace.add("limit", agent=self.id, reason=f"wall clock {spec.wall_clock_s} s")
        except JarvisError as exc:
            status, error = "failed", exc.info
        if status == "succeeded":
            failed = [r for r in state.results if r.status != "ok"]
            if state.results and len(failed) == len(state.results):
                last = failed[-1]
                status = "needs_user" if last.status == "denied" else "failed"
                error = last.error or ErrorInfo(
                    code=ErrorCode.EXTERNAL, message=f"{last.tool} {last.status}"
                )
        self.last_state = state  # actions (chat cards), sources and trust of this run
        return AgentResult(agent_id=self.id, status=status, answer=answer or None,  # type: ignore[arg-type]
                           artifacts=artifacts_of(state), steps=steps, error=error)  # fmt: skip
