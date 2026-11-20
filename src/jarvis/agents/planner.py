"""Planner (FR-ORC-003, prompt 14 §8.3): a multi-step request becomes an explicit ``Plan`` that
the user sees and runs (or edits, or cancels) before anything happens.

The plan comes from the model as structured output, then is checked here: every step names an
enabled agent, expected tools are within that agent's scope, ids are s1…sN, and checks use the
known vocabulary. An invalid plan is sent back once with the problems listed; if it is still
invalid, the planner gives up and the user is asked to rephrase (never a guessed plan).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from jarvis.agents.registry import AgentRegistry, matches
from jarvis.contracts.agents import Plan

log = logging.getLogger(__name__)
MAX_STEPS = 6

PLANNER_PROMPT = """You plan multi-step work for JARVIS, a local assistant on a Windows laptop.
Split the user's request into 2 to {max_steps} steps, in order. Each step is done by ONE agent:
{agents}
Rules:
- Only steps the user asked for; no extra checks, confirmations or reports.
- Step ids are s1, s2, ... Write each description as a short instruction with the exact paths,
  names and details from the request, so the agent can do it without seeing the request.
- expected_tools: tool names the agent will probably use (from its list).
- success_check: how to know the step worked, one of:
  {{"kind": "tool_ok", "value": "<tool name>"}}  the tool succeeded
  {{"kind": "file_exists", "value": "<full path>"}}  a file the step creates
  {{"kind": "url_contains", "value": "<text in a visited URL>"}}
  {{"kind": "tests_passed", "value": ""}}
  {{"kind": "answer_nonempty", "value": ""}}  the step produces text (search results, a summary)
Reply with JSON: {{"goal": "...", "steps": [{{"id": "s1", "description": "...", "agent_id": "...",
"expected_tools": [...], "success_check": {{...}}}}], "requires_approval": true}}"""

Structured = Callable[[str, str, type], Awaitable[Plan]]  # (system, user, schema) → instance


def describe_agents(registry: AgentRegistry, ids: list[str]) -> str:
    lines = []
    for a in ids:
        st = registry.status(a)
        if st.enabled and a != "main":
            lines.append(f"- {a}: {st.spec.description} Tools: {', '.join(st.tools[:14])}")
    return "\n".join(lines)


def check_plan(plan: Plan, registry: AgentRegistry) -> list[str]:
    problems: list[str] = []
    if len(plan.steps) > MAX_STEPS:
        problems.append(f"at most {MAX_STEPS} steps")
    for i, s in enumerate(plan.steps, 1):
        if s.id != f"s{i}":
            problems.append(f"step {i} must have id s{i}")
        if s.agent_id == "main" or s.agent_id not in registry.specs:
            problems.append(f"{s.id}: unknown agent {s.agent_id!r}")
            continue
        st = registry.status(s.agent_id)
        if not st.enabled:
            problems.append(f"{s.id}: agent {s.agent_id} is not available ({st.reason})")
            continue
        bad = [t for t in s.expected_tools if not matches(t, st.tools)]
        if bad:
            problems.append(f"{s.id}: {s.agent_id} cannot use {', '.join(bad)}")
    return problems


class Planner:
    def __init__(self, registry: AgentRegistry, structured: Structured) -> None:
        self.registry = registry
        self.structured = structured

    async def plan(
        self, goal: str, candidates: list[str], context: str = ""
    ) -> tuple[Plan | None, list[str]]:
        """Returns (plan, problems). ``candidates`` are the agents the router matched; every
        enabled agent is offered, the matched ones first."""
        ordered = candidates + [a for a in self.registry.specs if a not in candidates]
        system = PLANNER_PROMPT.format(
            max_steps=MAX_STEPS, agents=describe_agents(self.registry, ordered)
        )
        user = goal if not context else f"{goal}\n\nContext:\n{context}"
        problems: list[str] = []
        for attempt in range(2):
            ask = user if attempt == 0 else (f"{user}\n\nYour previous plan had problems: {'; '.join(problems)}. "
                                             "Return a corrected plan.")  # fmt: skip
            try:
                plan = await self.structured(system, ask, Plan)
            except Exception as exc:
                problems = [f"invalid plan format ({type(exc).__name__})"]
                log.info("planner output invalid: %s", exc)
                continue
            plan.steps = [s.model_copy(update={"id": f"s{i}"}) for i, s in enumerate(plan.steps, 1)]
            problems = check_plan(plan, self.registry)
            if not problems:
                return plan.model_copy(update={"requires_approval": True}), []
        return None, problems


def edit_plan(plan: Plan, keep: list[str]) -> Plan:
    """The user removed steps (plan card → Edit). Order is kept; at least one step remains."""
    steps = [s for s in plan.steps if s.id in set(keep)]
    if not steps:
        raise ValueError("a plan needs at least one step")
    return plan.model_copy(update={"steps": steps})
