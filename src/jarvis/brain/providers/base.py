"""Provider protocol plus shared behaviour (non-streaming chat, structured output, tool calls).

Concrete providers implement the transport (`stream`, `pull`, model listing). The generic
logic here is provider-independent and covered by the contract test suite.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ValidationError

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import (
    ChatChunk,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    LoadedModel,
    ModelInfo,
    ProviderHealth,
    PullProgress,
    ToolFunctionCall,
    Usage,
)

M = TypeVar("M", bound=BaseModel)


@runtime_checkable
class LLMProvider(Protocol):
    id: str

    async def health(self) -> ProviderHealth: ...
    async def list_models(self) -> list[ModelInfo]: ...
    async def show(self, model: str) -> ModelInfo: ...
    async def loaded(self) -> list[LoadedModel]: ...
    def stream(self, req: ChatRequest) -> AsyncIterator[ChatChunk]: ...
    async def chat(self, req: ChatRequest) -> ChatResponse: ...
    async def structured(self, req: ChatRequest, schema: type[M], *, repairs: int = 1) -> M: ...
    async def tool_call(self, req: ChatRequest, *, native: bool) -> ChatResponse: ...
    async def embed(self, model: str, texts: list[str]) -> list[list[float]]: ...
    def pull(self, model: str) -> AsyncIterator[PullProgress]: ...
    async def delete(self, model: str) -> None: ...
    async def unload(self, model: str) -> None: ...


class _ToolPlan(BaseModel):
    """Fallback schema for models without native tool calling."""

    tool_calls: list[ToolFunctionCall] = []
    answer: str | None = None


class ProviderBase:
    """Generic behaviour built on top of ``stream``."""

    id = "base"

    def stream(self, req: ChatRequest) -> AsyncIterator[ChatChunk]:  # pragma: no cover
        raise NotImplementedError

    async def chat(self, req: ChatRequest) -> ChatResponse:
        started = time.perf_counter()
        first_token_ms: float | None = None
        content: list[str] = []
        tool_calls: list[ToolFunctionCall] = []
        usage = Usage()
        done_reason = None
        async for chunk in self.stream(req):
            if first_token_ms is None and (chunk.content or chunk.tool_calls):
                first_token_ms = (time.perf_counter() - started) * 1000
            content.append(chunk.content)
            tool_calls.extend(chunk.tool_calls)
            if chunk.done:
                usage = chunk.usage or usage
                done_reason = chunk.done_reason
        return ChatResponse(
            model=req.model,
            message=ChatMessage(role="assistant", content="".join(content), tool_calls=tool_calls),
            done_reason=done_reason,
            usage=usage,
            first_token_ms=first_token_ms,
        )

    async def structured(self, req: ChatRequest, schema: type[M], *, repairs: int = 1) -> M:
        """Ask for JSON matching ``schema``; validate; on failure feed the error back and retry
        up to ``repairs`` times, then raise ``E_VALIDATION`` (FR-BRN-006)."""
        attempt_req = req.model_copy(update={"format": schema.model_json_schema()})
        last_error = ""
        for attempt in range(repairs + 1):
            resp = await self.chat(attempt_req)
            text = resp.message.content.strip()
            try:
                return schema.model_validate_json(_strip_fences(text))
            except (ValidationError, ValueError) as exc:
                last_error = str(exc).splitlines()[0][:300]
                if attempt == repairs:
                    break
                attempt_req = attempt_req.model_copy(
                    update={
                        "messages": [
                            *attempt_req.messages,
                            ChatMessage(role="assistant", content=text[:4000]),
                            ChatMessage(
                                role="user",
                                content=(
                                    "Your previous reply was not valid JSON for the required "
                                    f"schema ({last_error}). Reply again with only the JSON object."
                                ),
                            ),
                        ]
                    }
                )
        raise JarvisError.of(
            ErrorCode.VALIDATION,
            "The model did not return valid structured output.",
            hint="Try again, or switch to a larger model profile.",
            detail=last_error,
            schema=schema.__name__,
        )

    async def tool_call(self, req: ChatRequest, *, native: bool) -> ChatResponse:
        """Request tool calls. Native: pass ``tools`` to the model. Fallback: constrain the
        reply to a ``{tool_calls, answer}`` JSON object describing the same calls (FR-BRN-007)."""
        if native:
            return await self.chat(req)
        catalogue = json.dumps(
            [t.get("function", t) for t in req.tools], ensure_ascii=False, separators=(",", ":")
        )
        guide = ChatMessage(
            role="system",
            content=(
                "You can call these tools. Reply ONLY with JSON: "
                '{"tool_calls":[{"name":...,"arguments":{...}}],"answer":null} to call tools, '
                'or {"tool_calls":[],"answer":"..."} to answer directly.\nTools: ' + catalogue
            ),
        )
        plain = req.model_copy(update={"tools": [], "messages": [guide, *req.messages]})
        plan = await self.structured(plain, _ToolPlan)
        known = {t.get("function", t).get("name") for t in req.tools}
        calls = [c for c in plan.tool_calls if c.name in known]
        return ChatResponse(
            model=req.model,
            message=ChatMessage(role="assistant", content=plan.answer or "", tool_calls=calls),
            done_reason="stop",
        )


def _strip_fences(text: str) -> str:
    """Tolerate ```json fences some models add despite a JSON-schema format."""
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


def merge_tool_calls(raw: list[dict[str, Any]] | None) -> list[ToolFunctionCall]:
    calls = []
    for item in raw or []:
        fn = item.get("function", item)
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {"_raw": args}
        calls.append(ToolFunctionCall(name=fn.get("name", ""), arguments=args))
    return calls
