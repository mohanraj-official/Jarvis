"""LLM provider contracts (docs/09 M03, docs/11 §5). Provider-neutral: Ollama is one
implementation; others (OpenVINO, optional online providers) implement the same shapes."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ProfileName = Literal["fast", "balanced", "quality", "vision", "embedding"]
PROFILES: tuple[ProfileName, ...] = ("fast", "balanced", "quality", "vision", "embedding")


class ToolFunctionCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    images: list[str] = Field(default_factory=list)  # base64 (vision models)
    tool_calls: list[ToolFunctionCall] = Field(default_factory=list)
    tool_name: str | None = None  # for role="tool"


class GenerationOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperature: float | None = Field(default=None, ge=0, le=2)
    num_ctx: int | None = Field(default=None, ge=512, le=262_144)
    num_predict: int | None = Field(default=None, ge=1)
    num_thread: int | None = Field(default=None, ge=1, le=64)
    seed: int | None = None
    top_p: float | None = Field(default=None, ge=0, le=1)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    messages: list[ChatMessage]
    tools: list[dict[str, Any]] = Field(default_factory=list)  # JSON-schema function specs
    format: dict[str, Any] | None = None  # JSON schema for structured output
    options: GenerationOptions = Field(default_factory=GenerationOptions)
    keep_alive: str | None = None  # e.g. "10m"; "0" unloads immediately
    # None = server default. ModelManager sets False for "thinking" models (much faster on CPU)
    # and leaves None for others, which may reject the flag.
    think: bool | None = None


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    load_ms: float = 0.0
    prompt_eval_ms: float = 0.0
    eval_ms: float = 0.0
    total_ms: float = 0.0

    @property
    def tokens_per_second(self) -> float:
        return self.completion_tokens / (self.eval_ms / 1000) if self.eval_ms > 0 else 0.0


class ChatChunk(BaseModel):
    """One streamed piece. The final chunk has ``done=True`` and carries usage."""

    content: str = ""
    thinking: str = ""
    tool_calls: list[ToolFunctionCall] = Field(default_factory=list)
    done: bool = False
    done_reason: str | None = None
    usage: Usage | None = None


class ChatResponse(BaseModel):
    model: str
    message: ChatMessage
    done_reason: str | None = None
    usage: Usage = Field(default_factory=Usage)
    first_token_ms: float | None = None


class ModelInfo(BaseModel):
    name: str  # e.g. "qwen3:4b"
    size_bytes: int = 0
    family: str | None = None
    parameter_size: str | None = None
    quantization: str | None = None
    capabilities: list[str] = Field(
        default_factory=list
    )  # completion, tools, vision, thinking, embedding
    context_length: int | None = None
    modified_at: datetime | None = None


class LoadedModel(BaseModel):
    name: str
    size_bytes: int = 0
    size_vram_bytes: int = 0
    expires_at: datetime | None = None
    context_length: int | None = None


class ProviderHealth(BaseModel):
    provider: str
    status: Literal["not_installed", "stopped", "starting", "running", "error"]
    version: str | None = None
    managed: bool = False  # True when JARVIS started the server process
    detail: str = ""


class PullProgress(BaseModel):
    status: str
    completed: int = 0
    total: int = 0

    @property
    def fraction(self) -> float | None:
        return self.completed / self.total if self.total else None


class BenchmarkResult(BaseModel):
    model: str
    measured_at: datetime
    load_ms: float
    first_token_ms: float
    tokens_per_second: float
    prompt_tokens_per_second: float
    peak_rss_mb: float | None = None
    num_thread: int | None = None
    device: str = "cpu"
    cases: dict[str, Any] = Field(default_factory=dict)
