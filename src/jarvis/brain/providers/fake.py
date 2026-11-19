"""Deterministic scripted provider for tests (docs/15 §5).

Never registered by the application: it exists so orchestration/chat logic can be tested
independently of real model quality. Each queued reply is streamed token by token.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime

from jarvis.brain.providers.base import ProviderBase
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import (
    ChatChunk,
    ChatRequest,
    LoadedModel,
    ModelInfo,
    ProviderHealth,
    PullProgress,
    ToolFunctionCall,
    Usage,
)


class FakeProvider(ProviderBase):
    id = "fake"

    def __init__(
        self,
        replies: list[str | list[ToolFunctionCall] | Exception] | None = None,
        *,
        models: dict[str, list[str]] | None = None,
        token_delay: float = 0.0,
        responder: Callable[[ChatRequest], str | list[ToolFunctionCall]] | None = None,
    ) -> None:
        """``replies`` are consumed in order; ``responder`` (if given) chooses a reply from the
        request instead, which suits suites whose tests run in any order."""
        self.replies = list(replies or [])
        self.responder = responder
        self.models = models or {"fake:small": ["completion", "tools"]}
        self.token_delay = token_delay
        self.requests: list[ChatRequest] = []
        self.loaded_models: list[str] = []
        self.pulled: list[str] = []
        self.running = True

    async def health(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.id, status="running" if self.running else "stopped", version="fake"
        )

    async def list_models(self) -> list[ModelInfo]:
        return [
            ModelInfo(name=n, size_bytes=1_000_000, capabilities=c) for n, c in self.models.items()
        ]

    async def show(self, model: str) -> ModelInfo:
        if model not in self.models:
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"Model {model} is not installed.")
        return ModelInfo(name=model, capabilities=self.models[model], context_length=8192)

    async def loaded(self) -> list[LoadedModel]:
        return [LoadedModel(name=n) for n in self.loaded_models]

    async def stream(self, req: ChatRequest) -> AsyncIterator[ChatChunk]:  # type: ignore[override]
        self.requests.append(req)
        if req.model not in self.models:
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"Model {req.model} is not installed.")
        if req.model not in self.loaded_models:
            self.loaded_models.append(req.model)
        if self.responder is not None:
            reply = self.responder(req)
        else:
            reply = self.replies.pop(0) if self.replies else "ok"
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, list):
            yield ChatChunk(tool_calls=reply)
            yield ChatChunk(
                done=True, done_reason="stop", usage=Usage(completion_tokens=1, eval_ms=1)
            )
            return
        tokens = reply.split(" ")
        debt = 0.0
        for i, tok in enumerate(tokens):
            if self.token_delay:
                # Windows timers tick every ~15.6 ms unless something raises the resolution,
                # so sleep(0.001) per token would really take 15.6 ms. Keep the *average* delay
                # honest: yield every token, sleep once enough delay has built up.
                debt += self.token_delay
                if debt >= 0.016:
                    await asyncio.sleep(debt)
                    debt = 0.0
                else:
                    await asyncio.sleep(0)
            yield ChatChunk(content=tok if i == 0 else " " + tok)
        yield ChatChunk(
            done=True,
            done_reason="stop",
            usage=Usage(
                prompt_tokens=10,
                completion_tokens=len(tokens),
                eval_ms=len(tokens) * 10.0,
                load_ms=1.0,
            ),
        )

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        return [[float(len(t)), 1.0] for t in texts]

    async def pull(self, model: str) -> AsyncIterator[PullProgress]:  # type: ignore[override]
        total = 1000
        yield PullProgress(status="pulling manifest")
        for done in range(0, total + 1, 250):
            if self.token_delay:
                await asyncio.sleep(self.token_delay)
            yield PullProgress(status="downloading", completed=done, total=total)
        yield PullProgress(status="success")
        self.models.setdefault(model, ["completion"])
        self.pulled.append(model)

    async def delete(self, model: str) -> None:
        if self.models.pop(model, None) is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"Model {model} is not installed.")

    async def unload(self, model: str) -> None:
        if model in self.loaded_models:
            self.loaded_models.remove(model)

    @staticmethod
    def now() -> datetime:
        return datetime.now(UTC)


class FakeRuntime:
    """Stands in for OllamaRuntime in tests: reports a chosen state, never starts processes."""

    def __init__(self, status: str = "stopped", version: str = "0.40.16") -> None:
        self.state = status
        self.version = version
        self.started = 0
        self.stopped = 0
        self.managed = False

    async def status(self) -> ProviderHealth:
        detail = {
            "stopped": "Ollama is installed but not running.",
            "not_installed": "Ollama is not installed.",
        }.get(self.state, "")
        return ProviderHealth(
            provider="ollama", status=self.state, version=self.version, detail=detail
        )  # type: ignore[arg-type]

    async def start(self) -> ProviderHealth:
        self.started += 1
        self.state = "running"
        return await self.status()

    async def stop(self) -> None:
        self.stopped += 1

    def start_watchdog(self) -> None:
        return None
