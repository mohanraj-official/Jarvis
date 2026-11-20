"""Orchestrator (M14, FR-ORC-001…007, ADR-037).

Per chat turn:
1. **Route** (keyword router, instant): which tools fit the request, which specialist agents
   it concerns, and whether it needs a plan.
2. **One agent** (most requests): the chat turn runs as that agent: its tools only (offered
   *and* enforced by the executor), its limits, loop detection and retries; a request that
   touches several agents without sequencing runs as the main assistant with the matched tools.
3. **Plan** (several agents, one after another): the planner writes an explicit plan; the chat
   shows it as a card; nothing runs until the user presses Run (optionally after removing
   steps). Each step is a child task run by its agent; results are verified; failures stop the
   run and offer Retry / Skip / Cancel.

Everything is traced as task events (Agents page, chat). Plans are fixed once approved:
content read during the run (web pages, files) can never add steps (SC-19).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from jarvis.agents.base import Agent, RunContext
from jarvis.agents.planner import Planner, edit_plan
from jarvis.agents.registry import AgentRegistry
from jarvis.agents.router import RouteResult, classify, llm_route, tools_for
from jarvis.agents.trace import Trace, short
from jarvis.agents.verifier import verify
from jarvis.contracts.agents import AgentRequest, AgentResult, ContextItem, Plan
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import ChatMessage
from jarvis.contracts.tasks import TaskSpec
from jarvis.contracts.tools import PermissionLevel, ToolSpec, TrustLevel
from jarvis.core.config import AgentSettings

log = logging.getLogger(__name__)
STEP_RETRIES = 2
HANDOFF_CHARS = 3000


@dataclass
class TurnScope:
    agent_id: str
    specs: list[ToolSpec]
    allowed: frozenset[str]
    max_level: PermissionLevel
    max_steps: int
    max_calls: int


class Orchestrator:
    def __init__(self, registry: AgentRegistry, loop, models, tasks, bus, security, conversations,
                 store=None) -> None:  # fmt: skip
        self.registry = registry
        self.store = store
        if store is not None:
            registry.user_disabled = set(store.current.agents.disabled)
        self.loop = loop  # ToolLoop
        self.models = models
        self.tasks = tasks
        self.bus = bus
        self.security = security
        self.repo = conversations  # ConversationRepository
        self.planner = Planner(registry, self._structured)
        self._runs: dict[str, str] = {}  # plan message id → running task id

    # -- routing -----------------------------------------------------------------------------------
    def available_tools(self) -> set[str]:
        return {s.name for s in self.loop.registry.specs(llm_visible_only=True)
                if (rule := self.security.loaded.rule_for(s.name)) is not None and rule[1].default != "deny"}  # fmt: skip

    def route(self, text: str) -> RouteResult:
        enabled = {a for a in self.registry.specs if self.registry.enabled(a)}
        return classify(text, self.available_tools(), self.registry.by_route(), enabled)

    @property
    def settings(self) -> AgentSettings:
        return self.store.current.agents if self.store is not None else AgentSettings()

    @property
    def planning_enabled(self) -> bool:
        return self.settings.planner

    def set_enabled(self, agent_id: str, on: bool) -> None:
        """Agents page switch (the main assistant cannot be turned off)."""
        if agent_id not in self.registry.specs or agent_id == "main":
            raise JarvisError.of(ErrorCode.VALIDATION, f"{agent_id} cannot be switched.")
        disabled = set(self.settings.disabled)
        disabled.discard(agent_id) if on else disabled.add(agent_id)
        self.registry.user_disabled = disabled
        if self.store is not None:
            self.store.update({"agents": {"disabled": sorted(disabled)}})

    async def decide(self, text: str) -> RouteResult:
        """Keyword routing; with ``agents.router = "llm"`` the model's structured Decision
        overrides it (measured slower and less accurate on this laptop, docs/06 §0.7)."""
        route = self.route(text)
        if self.settings.router != "llm":
            return route
        agents = {a: self.registry.specs[a].description for a in self.registry.specs
                  if a != "main" and self.registry.enabled(a)}  # fmt: skip
        d = await llm_route(text, agents, self._structured)
        if d.kind == "answer":
            return RouteResult(route.groups, [], [], False)
        if d.kind == "plan":
            return RouteResult(route.groups, route.tools, route.agents, len(route.agents) >= 1)
        if d.kind == "delegate" and d.agent in agents:
            own = self.registry.effective_tools(d.agent)
            tools = [x for x in route.tools if x in own] or own[:16]
            return RouteResult(route.groups, tools, [d.agent], False)
        return route

    def scope_for_turn(self, route: RouteResult) -> TurnScope:
        agent_id = route.agent if self.registry.enabled(route.agent) else "main"
        spec = self.registry.specs[agent_id]
        effective = set(self.registry.effective_tools(agent_id))
        if agent_id == "main":
            names = [n for n in route.tools if n in effective]
        else:  # the limit applies to this agent's own tools, not the whole match (Phase 17)
            names = tools_for(route.groups, effective & self.available_tools()) or [
                n for n in route.tools if n in effective
            ]  # e.g. the optional model router picked an agent no keyword group matched
        specs = [self.loop.registry.get(n).spec for n in names if self.loop.registry.get(n)]
        return TurnScope(agent_id, specs, frozenset(s.name for s in specs), spec.max_level,
                         spec.max_steps, spec.max_tool_calls)  # fmt: skip

    # -- model helpers --------------------------------------------------------------------------------
    async def _structured(self, system: str, user: str, schema: type) -> Any:
        msgs = [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]
        return await self.models.structured(
            "balanced", msgs, schema, options={"temperature": 0.1, "num_predict": 900}
        )

    async def _ask(self, system: str, user: str, max_tokens: int) -> str:
        msgs = [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]
        resp = await self.models.chat(
            "balanced", msgs, options={"temperature": 0.0, "num_predict": max_tokens}
        )
        return resp.message.content or ""

    # -- planning ---------------------------------------------------------------------------------------
    async def make_plan(
        self, text: str, route: RouteResult, trace: Trace
    ) -> tuple[Plan | None, list[str]]:
        plan, problems = await self.planner.plan(text, route.agents)
        if plan is not None:
            trace.add("plan", goal=short(plan.goal), steps=[
                {"id": s.id, "agent": s.agent_id, "description": short(s.description, 160)} for s in plan.steps])  # fmt: skip
        else:
            trace.add("plan", goal=short(text), problems=problems)
        return plan, problems

    @staticmethod
    def plan_text(plan: Plan) -> str:
        lines = [f"Here is my plan for: **{plan.goal}**", ""]
        for i, s in enumerate(plan.steps, 1):
            lines.append(f"{i}. {s.description} *({s.agent_id})*")
        lines += [
            "",
            "Nothing has been done yet. Press **Run** to start, remove steps first, or cancel.",
        ]
        return "\n".join(lines)

    # -- running a plan -----------------------------------------------------------------------------------
    async def run_plan(
        self, message_id: str, keep: list[str] | None = None, start_at: str | None = None
    ) -> str:
        """Start (or continue) the plan stored on ``message_id``. Returns the run's task id."""
        msg = await self.repo.get_message(message_id)
        if msg is None or "plan" not in msg.metadata:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That plan no longer exists.")
        if message_id in self._runs:
            raise JarvisError.of(ErrorCode.CONFLICT, "This plan is already running.")
        meta = dict(msg.metadata)
        plan = Plan.model_validate(meta["plan"])
        state = meta.get("plan_state") or {}
        if state.get("status") in ("done", "cancelled"):
            raise JarvisError.of(
                ErrorCode.CONFLICT, "This plan has finished; ask again for a new one."
            )
        if keep is not None and state.get("status", "proposed") == "proposed":
            edited = edit_plan(plan, keep)
            if len(edited.steps) != len(plan.steps):
                state["removed"] = [s.id for s in plan.steps if s.id not in keep]
            plan = edited
            meta["plan"] = plan.model_dump(mode="json")
        steps_state = state.get("steps") or {s.id: {"status": "pending"} for s in plan.steps}
        state.update({"status": "running", "steps": steps_state})
        meta["plan_state"] = state
        await self._save(msg.conversation_id, message_id, meta)
        spec = TaskSpec(kind="agent.run", title=f"Plan: {plan.goal}"[:120], resource_class="llm", priority=70,
                        notify="on_failure", timeout_s=3 * 3600,
                        input={"conversation_id": msg.conversation_id, "message_id": message_id})  # fmt: skip
        handle = await self.tasks.submit(
            spec, self._run(msg.conversation_id, message_id, plan, start_at)
        )
        self._runs[message_id] = handle.id
        meta["plan_state"]["run_id"] = handle.id
        await self._save(msg.conversation_id, message_id, meta)
        return handle.id

    async def step_action(self, message_id: str, action: str) -> str | None:
        """After a step failed: ``retry`` it, ``skip`` it, or ``cancel`` the rest."""
        msg = await self.repo.get_message(message_id)
        if msg is None or "plan" not in msg.metadata:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That plan no longer exists.")
        meta = dict(msg.metadata)
        state = meta.get("plan_state") or {}
        failed = state.get("failed_step")
        if state.get("status") != "needs_user" or not failed:
            raise JarvisError.of(ErrorCode.CONFLICT, "The plan is not waiting for you.")
        plan = Plan.model_validate(meta["plan"])
        ids = [s.id for s in plan.steps]
        if action == "cancel":
            return await self.cancel(message_id)
        if action == "skip":
            state["steps"][failed] = {**state["steps"].get(failed, {}), "status": "skipped"}
            nxt = ids.index(failed) + 1
            if nxt >= len(ids):
                state["status"] = "done"
                meta["plan_state"] = state
                await self._save(msg.conversation_id, message_id, meta)
                await self._final_message(msg.conversation_id, plan, state, [])
                return None
            start = ids[nxt]
        elif action == "retry":
            start = failed
        else:
            raise JarvisError.of(ErrorCode.VALIDATION, f"Unknown action {action!r}.")
        state.pop("failed_step", None)
        meta["plan_state"] = state
        await self._save(msg.conversation_id, message_id, meta)
        return await self.run_plan(message_id, start_at=start)

    async def cancel(self, message_id: str) -> None:
        run = self._runs.get(message_id)
        if run is not None:
            await self.tasks.cancel(run)
            return None
        msg = await self.repo.get_message(message_id)
        if msg is not None and "plan" in msg.metadata:
            meta = dict(msg.metadata)
            state = meta.get("plan_state") or {}
            if state.get("status") not in ("done", "cancelled"):
                state["status"] = "cancelled"
                meta["plan_state"] = state
                await self._save(msg.conversation_id, message_id, meta)
        return None

    def _run(self, cid: str, mid: str, plan: Plan, start_at: str | None):
        async def run(ctx) -> dict[str, Any]:
            trace = Trace(ctx)
            msg = await self.repo.get_message(mid)
            meta = dict(msg.metadata) if msg else {"plan": plan.model_dump(mode="json")}
            state = meta.setdefault("plan_state", {"status": "running", "steps": {}})
            if state.get("removed"):
                trace.add("plan.edited", removed=state["removed"])
            ids = [s.id for s in plan.steps]
            first = ids.index(start_at) if start_at in ids else 0
            handoff: list[ContextItem] = [ContextItem(**c) for c in state.get("context", [])]
            actions: list[dict] = list(state.get("actions", []))
            try:
                for i, step in enumerate(plan.steps[first:], first):
                    ctx.progress(
                        i / len(plan.steps),
                        f"Step {i + 1} of {len(plan.steps)}: {short(step.description, 60)}",
                    )
                    state["steps"][step.id] = {"status": "running", "agent": step.agent_id}
                    meta["plan_state"] = state
                    await self._save(cid, mid, meta)
                    trace.add(
                        "step.started",
                        step=step.id,
                        agent=step.agent_id,
                        description=short(step.description),
                    )
                    trace.add("handoff", to=step.agent_id, step=step.id, context_items=len(handoff),
                              untrusted=any(c.trust is TrustLevel.UNTRUSTED for c in handoff))  # fmt: skip
                    result, verification, agent = None, None, None
                    for attempt in range(STEP_RETRIES + 1):
                        result, agent = await self._run_step(ctx, cid, plan, step, handoff, trace)
                        verification = await verify(step.success_check, result, self._ask)
                        trace.add("verify", step=step.id, ok=verification.ok, method=verification.method,
                                  detail=short(verification.detail, 200))  # fmt: skip
                        if (
                            verification.ok
                            or not (result.error and result.error.retryable)
                            or attempt == STEP_RETRIES
                        ):
                            break
                        trace.add(
                            "retry", step=step.id, attempt=attempt + 1, error=result.error.message
                        )
                    assert result is not None and verification is not None and agent is not None
                    st = agent.last_state
                    if st is not None:
                        actions += st.actions
                    ok = verification.ok
                    state["steps"][step.id] = {
                        "status": "done" if ok else "failed", "agent": step.agent_id,
                        "detail": short(result.answer or verification.detail, 400),
                        "error": result.error.message if result.error and not ok else (None if ok else verification.detail),
                    }  # fmt: skip
                    trace.add(
                        "step.finished", step=step.id, status=state["steps"][step.id]["status"]
                    )
                    untrusted = st is not None and st.origin.level is TrustLevel.UNTRUSTED
                    if result.answer:
                        handoff.append(ContextItem(kind="step_result", text=f"{step.id} ({step.agent_id}): {result.answer[:HANDOFF_CHARS]}",
                                                   trust=TrustLevel.UNTRUSTED if untrusted else TrustLevel.TRUSTED,
                                                   source=f"step {step.id}"))  # fmt: skip
                    for a in result.artifacts[:10]:
                        handoff.append(
                            ContextItem(
                                kind="artifact",
                                text=f"{a.kind}: {a.value}",
                                source=f"step {step.id}",
                            )
                        )
                    state["context"] = [c.model_dump(mode="json") for c in handoff][-12:]
                    state["actions"] = actions
                    if not ok:
                        state.update({"status": "needs_user", "failed_step": step.id})
                        meta["plan_state"] = state
                        await self._save(cid, mid, meta)
                        trace.add("run.finished", status="needs_user", step=step.id)
                        return {"status": "needs_user", "step": step.id}
                    meta["plan_state"] = state
                    await self._save(cid, mid, meta)
                state["status"] = "done"
                meta["plan_state"] = state
                await self._save(cid, mid, meta)
                trace.add("run.finished", status="done")
                await self._final_message(cid, plan, state, actions)
                return {"status": "done"}
            except asyncio.CancelledError:
                for sid, s in state["steps"].items():
                    if s.get("status") in ("running", "pending"):
                        state["steps"][sid] = {**s, "status": "cancelled"}
                state["status"] = "cancelled"
                meta["plan_state"] = state
                await asyncio.shield(self._save(cid, mid, meta))
                trace.add("run.finished", status="cancelled")
                raise
            except Exception:
                state["status"] = "failed"
                meta["plan_state"] = state
                await self._save(cid, mid, meta)
                trace.add("run.finished", status="failed")
                raise
            finally:
                self._runs.pop(mid, None)

        return run

    async def _run_step(
        self, ctx, cid: str, plan: Plan, step, handoff: list[ContextItem], trace: Trace
    ):
        agent = Agent(step.agent_id, self.registry, self.loop, self.models, self.security)
        origin = (
            TrustLevel.UNTRUSTED
            if any(c.trust is TrustLevel.UNTRUSTED for c in handoff)
            else TrustLevel.TRUSTED
        )
        req = AgentRequest(goal=step.description, origin=origin, conversation_id=cid, parent_task_id=ctx.task_id,
                           context=handoff)  # fmt: skip
        holder: dict[str, AgentResult] = {}

        async def child(step_ctx) -> dict[str, Any]:
            rc = RunContext(task_ctx=step_ctx, trace=trace.child(step_ctx), depth=1,
                            caller_tools=set(self.registry.effective_tools("main")),
                            caller_level=self.registry.specs["main"].max_level)  # fmt: skip
            holder["r"] = await agent.run(req, rc)
            return {"status": holder["r"].status}

        handle = await ctx.spawn_child(
            TaskSpec(kind="agent.step", title=f"{step.id} · {self.registry.specs[step.agent_id].name}: {step.description}"[:120],
                     resource_class="io", priority=70, notify="never",
                     timeout_s=self.registry.specs[step.agent_id].wall_clock_s + 60),
            child,
        )  # fmt: skip
        snap = await handle.wait()
        if "r" not in holder:
            from jarvis.contracts.errors import ErrorInfo

            err = snap.error or ErrorInfo(
                code=ErrorCode.INTERNAL, message="The step stopped unexpectedly."
            )
            return AgentResult(agent_id=step.agent_id, status="failed", error=err), agent
        return holder["r"], agent

    async def _final_message(self, cid: str, plan: Plan, state: dict, actions: list[dict]) -> None:
        marks = {"done": "✓", "skipped": "↷", "failed": "✗", "cancelled": "–"}
        lines = [f"**Plan finished:** {plan.goal}", ""]
        last = ""
        for i, s in enumerate(plan.steps, 1):
            st = state["steps"].get(s.id, {})
            status = st.get("status", "pending")
            lines.append(f"{i}. {marks.get(status, '·')} {s.description}")
            if status == "done" and st.get("detail"):
                last = st["detail"]
        if last:
            lines += ["", last]
        msg = await self.repo.add_message(cid, "assistant", "\n".join(lines), status="complete",
                                          metadata={"actions": actions[-30:], "plan_result": True})  # fmt: skip
        self.bus.publish("chat.message.created", msg)
        self.bus.publish("chat.message.completed", msg)

    async def _save(self, cid: str, mid: str, meta: dict) -> None:
        await self.repo.set_metadata(mid, meta)
        self.bus.publish("agent.plan.updated", {"conversation_id": cid, "message_id": mid,
                                                "plan": meta.get("plan"), "state": meta.get("plan_state")})  # fmt: skip

    # -- programmatic entry (M14 Orchestrator.handle) ---------------------------------------------------
    async def handle(self, req: AgentRequest, ctx: Any = None) -> AgentResult:
        """Route a request without the chat: one agent runs it headless, or a plan is returned
        for the caller to show (status ``needs_user``; nothing is executed)."""
        trace = Trace(ctx)
        route = self.route(req.goal)
        trace.add(
            "route",
            agent=route.agent,
            agents=route.agents,
            groups=route.groups,
            plan=route.needs_plan,
        )
        if route.needs_plan:
            plan, problems = await self.make_plan(req.goal, route, trace)
            if plan is None:
                return AgentResult(agent_id="main", status="needs_user",
                                   answer="I could not make a reliable plan: " + "; ".join(problems))  # fmt: skip
            return AgentResult(agent_id="main", status="needs_user", answer=self.plan_text(plan))
        agent_id = (
            route.agent if route.agent != "main" and self.registry.enabled(route.agent) else "main"
        )
        agent = Agent(agent_id, self.registry, self.loop, self.models, self.security)
        trace.add(
            "handoff",
            to=agent_id,
            step=None,
            context_items=len(req.context),
            untrusted=req.origin is TrustLevel.UNTRUSTED,
        )
        return await agent.run(req, RunContext(task_ctx=ctx, trace=trace))
