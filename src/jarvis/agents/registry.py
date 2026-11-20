"""Agent registry (FR-ORC-001, FR-ORC-004): loads ``config/agents.toml``, validates it against
the registered tools, and works out what each agent may effectively do.

``effective tools = agent.allowed_tools ∩ policy (not "deny") ∩ capability available``;
``effective level = min(agent.max_level, caller level)`` (docs/11 §4.2).
"""

from __future__ import annotations

import fnmatch
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.contracts.agents import AgentSpec
from jarvis.contracts.tools import PermissionLevel

PROMPTS = Path(__file__).resolve().parent / "prompts"


class AgentConfigError(ValueError):
    """``agents.toml`` is invalid: start-up stops with this message."""


@dataclass
class AgentStatus:
    spec: AgentSpec
    enabled: bool
    reason: str = ""  # why it is disabled
    tools: list[str] = field(default_factory=list)  # effective tools (sorted)


def matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def load_agents(
    path: Path, tool_names: set[str], route_groups: set[str] | None = None
) -> list[AgentSpec]:
    """Parse and validate. Unknown tool patterns, duplicate ids, missing prompt files and unknown
    route groups are errors (raise :class:`AgentConfigError`)."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise AgentConfigError(f"{path.name} cannot be read: {exc}") from None
    items = raw.get("agent")
    if not isinstance(items, list) or not items:
        raise AgentConfigError(f"{path.name} defines no [[agent]] entries")
    specs: list[AgentSpec] = []
    errors: list[str] = []
    for i, item in enumerate(items, 1):
        try:
            spec = AgentSpec.model_validate(item)
        except Exception as exc:  # pydantic ValidationError: keep the message short
            errors.append(f"agent #{i}: {str(exc).splitlines()[0]} ({exc})"[:400])
            continue
        for pattern in spec.allowed_tools:
            if not any(fnmatch.fnmatchcase(t, pattern) for t in tool_names):
                errors.append(
                    f"agent {spec.id}: allowed tool {pattern!r} matches no registered tool"
                )
        if not (PROMPTS / spec.system_prompt).is_file():
            errors.append(f"agent {spec.id}: prompt {spec.system_prompt!r} not found")
        if route_groups is not None:
            for r in spec.routes:
                if r not in route_groups:
                    errors.append(f"agent {spec.id}: route group {r!r} does not exist")
        specs.append(spec)
    ids = [s.id for s in specs]
    for dup in sorted({x for x in ids if ids.count(x) > 1}):
        errors.append(f"agent id {dup!r} is defined twice")
    if "main" not in ids:
        errors.append("the 'main' agent is required")
    owners: dict[str, str] = {}
    for s in specs:
        for r in s.routes:
            if r in owners:
                errors.append(f"route group {r!r} belongs to both {owners[r]} and {s.id}")
            owners[r] = s.id
    if errors:
        raise AgentConfigError("; ".join(errors))
    return specs


class AgentRegistry:
    def __init__(self, specs: list[AgentSpec], *, tool_levels: dict[str, PermissionLevel],
                 tool_capability: dict[str, str | None], policy_allows, capability_usable,
                 user_disabled: set[str] | None = None) -> None:  # fmt: skip
        """``policy_allows(tool) -> bool`` (policy rule exists and is not "deny");
        ``capability_usable(cap) -> tuple[bool, str]``."""
        self.specs = {s.id: s for s in specs}
        self.tool_levels = tool_levels
        self.tool_capability = tool_capability
        self.policy_allows = policy_allows
        self.capability_usable = capability_usable
        self.user_disabled = set(user_disabled or ())

    def get(self, agent_id: str) -> AgentSpec | None:
        return self.specs.get(agent_id)

    def by_route(self) -> dict[str, str]:
        return {r: s.id for s in self.specs.values() for r in s.routes}

    def status(self, agent_id: str) -> AgentStatus:
        spec = self.specs[agent_id]
        tools = self.effective_tools(agent_id)
        if not spec.enabled:
            return AgentStatus(spec, False, "Disabled in agents.toml.", tools)
        if agent_id in self.user_disabled and agent_id != "main":
            return AgentStatus(spec, False, "Turned off on the Agents page.", tools)
        if spec.capability:
            ok, why = self.capability_usable(spec.capability)
            if not ok:
                return AgentStatus(
                    spec, False, why or f"{spec.capability} is not available.", tools
                )
        if not tools:
            return AgentStatus(spec, False, "None of its tools is currently allowed.", tools)
        return AgentStatus(spec, True, "", tools)

    def all_status(self) -> list[AgentStatus]:
        return [self.status(a) for a in self.specs]

    def enabled(self, agent_id: str) -> bool:
        return agent_id in self.specs and self.status(agent_id).enabled

    def effective_tools(self, agent_id: str, max_level: PermissionLevel | None = None) -> list[str]:
        spec = self.specs[agent_id]
        level = min(spec.max_level, max_level) if max_level is not None else spec.max_level
        out = []
        for name, tool_level in self.tool_levels.items():
            if (
                not matches(name, spec.allowed_tools)
                or tool_level > level
                or not self.policy_allows(name)
            ):
                continue
            cap = self.tool_capability.get(name)
            if cap and not self.capability_usable(cap)[0]:
                continue
            out.append(name)
        return sorted(out)

    def delegate_scope(self, parent: AgentSpec, child_id: str, parent_tools: set[str] | None = None,
                       ) -> tuple[set[str], PermissionLevel]:  # fmt: skip
        """What a delegated agent may do: never more than the caller (docs/11 §4.2)."""
        child = self.specs[child_id]
        level = PermissionLevel(min(parent.max_level, child.max_level))
        tools = set(self.effective_tools(child_id, level))
        caller = parent_tools if parent_tools is not None else set(self.effective_tools(parent.id))
        return tools & caller, level
