"""Tool registry (FR-SEC-001): unique names, specs validated at registration."""

from __future__ import annotations

from collections.abc import Iterable

from jarvis.contracts.tools import ToolSpec
from jarvis.tools.base import Tool, validate_spec


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        validate_spec(tool)
        name = tool.spec.name
        if name in self._tools:
            raise ValueError(f"tool {name!r} is already registered")
        self._tools[name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def specs(self, *, llm_visible_only: bool = False) -> list[ToolSpec]:
        specs = [t.spec for t in self._tools.values()]
        if llm_visible_only:
            specs = [s for s in specs if s.llm_visible]
        return sorted(specs, key=lambda s: s.name)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)
