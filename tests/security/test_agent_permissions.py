"""Agent permission rules (prompt 14 §10, docs/11 §4.2) checked against the shipped
``config/agents.toml`` and the shipped tools:

- no agent can reach a tool outside its allowlist, above its level, or denied by policy;
- only the system agent (and the main assistant) can reach administrator (UAC) tools;
- the read-only research agent cannot change files or act on websites;
- delegation never widens a scope, and nesting deeper than 2 is refused;
- a plan carries descriptions only: it cannot carry tool calls or arguments, so content read
  during a run (SC-19) has no way to smuggle actions into an approved plan.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.agents.base import MAX_DEPTH, Agent, RunContext
from jarvis.agents.registry import AgentRegistry, load_agents, matches
from jarvis.agents.router import GROUPS
from jarvis.contracts.agents import Plan, PlanStep
from jarvis.contracts.errors import JarvisError
from jarvis.contracts.tools import PermissionLevel
from jarvis.security.policy import load_policy
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.builtin.dev import dev_tools
from jarvis.tools.builtin.image import image_tools
from jarvis.tools.builtin.media import media_tools
from jarvis.tools.builtin.memory import memory_tools
from jarvis.tools.builtin.vision import vision_tools
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.limits import Limits
from jarvis.tools.undo import UndoStore

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]
SPECS = [t.spec for t in [
    *builtin_tools(Limits(), undo=UndoStore(None), guard=object(), procs=object(), templates={}, elevation=object()),
    *web_tools(None, Path("."), Path(".")), *memory_tools(None), *vision_tools(None), *dev_tools(None),
    *image_tools(None, None), *media_tools(None),
]]  # fmt: skip
POLICY = load_policy(REPO / "config" / "permission_policy.toml")
AGENTS = load_agents(REPO / "config" / "agents.toml", {s.name for s in SPECS}, set(GROUPS))
REG = AgentRegistry(
    AGENTS, tool_levels={s.name: s.level for s in SPECS}, tool_capability={s.name: s.capability for s in SPECS},
    policy_allows=lambda n: (r := POLICY.rule_for(n)) is not None and r[1].default != "deny",
    capability_usable=lambda c: (True, ""),
)  # fmt: skip
LEVEL = {s.name: s.level for s in SPECS}


@pytest.mark.parametrize("agent", [a.id for a in AGENTS])
def test_effective_tools_stay_inside_allowlist_and_level(agent: str) -> None:
    spec = REG.specs[agent]
    for name in REG.effective_tools(agent):
        assert matches(name, spec.allowed_tools), (agent, name)
        assert LEVEL[name] <= spec.max_level, (agent, name)


def test_only_system_and_main_reach_administrator_tools() -> None:
    for a in AGENTS:
        admin = [n for n in REG.effective_tools(a.id) if LEVEL[n] >= PermissionLevel.ELEVATED]
        assert not admin or a.id in ("main", "system"), (a.id, admin)


def test_research_agent_is_read_only_on_disk_and_on_websites() -> None:
    tools = set(REG.effective_tools("research"))
    assert tools and not any(
        t.startswith(("fs.", "apps.", "dev.", "git.", "memory.")) for t in tools
    )
    assert not tools & {"web.click", "web.fill", "web.submit", "web.download"}


def test_vision_agent_cannot_change_anything() -> None:
    assert all(LEVEL[t] == PermissionLevel.READ for t in REG.effective_tools("vision"))


@pytest.mark.parametrize("caller", [a.id for a in AGENTS])
@pytest.mark.parametrize("child", [a.id for a in AGENTS if a.id != "main"])
def test_delegation_never_widens_scope(caller: str, child: str) -> None:
    tools, level = REG.delegate_scope(REG.specs[caller], child)
    assert tools <= set(REG.effective_tools(caller)) and tools <= set(REG.effective_tools(child))
    assert level <= REG.specs[caller].max_level and level <= REG.specs[child].max_level


def test_delegation_depth_is_bounded() -> None:
    agent = Agent("files", REG, None, None, None)
    agent.scope(RunContext(depth=MAX_DEPTH))
    with pytest.raises(JarvisError, match="deeper"):
        agent.scope(RunContext(depth=MAX_DEPTH + 1))


def test_plans_cannot_carry_tool_calls() -> None:
    assert set(PlanStep.model_fields) == {
        "id",
        "description",
        "agent_id",
        "expected_tools",
        "success_check",
    }
    assert set(Plan.model_fields) == {"goal", "steps", "requires_approval"}
    with pytest.raises(ValueError):
        PlanStep.model_validate({"id": "s1", "description": "x y z", "agent_id": "files",
                                 "tool_calls": [{"tool": "fs.delete", "args": {}}]})  # fmt: skip
    with pytest.raises(ValueError):
        Plan.model_validate({"goal": "g", "steps": [{"id": f"s{i}", "description": "step", "agent_id": "files"}
                                                    for i in range(1, 10)]})  # max 8 steps  # fmt: skip
