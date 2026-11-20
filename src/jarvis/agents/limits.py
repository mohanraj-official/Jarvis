"""Run limits and loop detection (FR-ORC-005, docs/12 §9).

- steps, tool calls and wall-clock time per agent run (from ``AgentSpec``);
- the same tool with the same arguments 3 times → stop;
- 3 steps in a row without progress (every call failed, was refused, or repeated an earlier
  call) → stop;
- retries: only for errors marked retryable, at most 2 per call.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from jarvis.contracts.agents import AgentSpec

MAX_SAME_CALL = 3
MAX_IDLE_STEPS = 3
MAX_RETRIES = 2


def call_key(tool: str, args: dict[str, Any]) -> str:
    return tool + ":" + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)


@dataclass
class RunLimits:
    max_steps: int
    max_tool_calls: int
    wall_clock_s: float
    started: float = field(default_factory=time.monotonic)
    steps: int = 0
    calls: int = 0

    @classmethod
    def of(cls, spec: AgentSpec) -> RunLimits:
        return cls(spec.max_steps, spec.max_tool_calls, float(spec.wall_clock_s))

    @property
    def calls_left(self) -> int:
        return self.max_tool_calls - self.calls

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def exceeded(self) -> str | None:
        """Why the run must stop now, or None."""
        if self.steps >= self.max_steps:
            return f"{self.max_steps} steps"
        if self.calls >= self.max_tool_calls:
            return f"{self.max_tool_calls} tool calls"
        if self.elapsed() >= self.wall_clock_s:
            return f"{self.wall_clock_s:g} s"
        return None


class LoopDetector:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.idle_steps = 0
        self.reason: str | None = None

    def record_call(self, tool: str, args: dict[str, Any]) -> bool:
        """Count a call; True if it is new (first time with these arguments)."""
        key = call_key(tool, args)
        self.counts[key] = self.counts.get(key, 0) + 1
        if self.counts[key] >= MAX_SAME_CALL:
            self.reason = f"{tool} was called {MAX_SAME_CALL} times with the same arguments"
        return self.counts[key] == 1

    def would_repeat(self, tool: str, args: dict[str, Any]) -> bool:
        """True if this call would be the MAX_SAME_CALL-th identical one (refuse it)."""
        return self.counts.get(call_key(tool, args), 0) + 1 >= MAX_SAME_CALL

    def end_step(self, progressed: bool) -> None:
        self.idle_steps = 0 if progressed else self.idle_steps + 1
        if self.idle_steps >= MAX_IDLE_STEPS and self.reason is None:
            self.reason = f"no progress in {MAX_IDLE_STEPS} steps in a row"

    @property
    def stuck(self) -> bool:
        return self.reason is not None
