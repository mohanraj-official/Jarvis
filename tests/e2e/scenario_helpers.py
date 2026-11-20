"""Helpers shared by the scenario tests (scripted model calls and tool results)."""

from __future__ import annotations

import json
from typing import Any

from jarvis.contracts.llm import ChatRequest, ToolFunctionCall


def call(tool: str, /, **args) -> ToolFunctionCall:
    return ToolFunctionCall(name=tool, arguments=args)


def tool_msgs(req: ChatRequest) -> list:
    return [m for m in req.messages if m.role == "tool"]


def payload(content: str) -> Any:
    """A tool result as the model sees it (untrusted results come wrapped)."""
    if content.startswith("<untrusted_content"):
        content = content.split("\n", 1)[1].rsplit("\n</untrusted_content>", 1)[0]
    return json.loads(content)
