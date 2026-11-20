"""Ollama provider over its local HTTP API (FR-BRN-001/002/005).

Security: the base URL must be a loopback address; no other host is ever contacted
(model downloads are performed by the Ollama server itself on ``/api/pull``).
Cancellation: leaving the ``async with client.stream(...)`` block closes the connection,
which makes Ollama abort generation.
"""

from __future__ import annotations

import ipaddress
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from jarvis.brain.providers.base import ProviderBase, merge_tool_calls
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import (
    ChatChunk,
    ChatRequest,
    LoadedModel,
    ModelInfo,
    ProviderHealth,
    PullProgress,
    Usage,
)

log = logging.getLogger(__name__)
DEFAULT_URL = "http://127.0.0.1:11434"
_NS = 1_000_000  # nanoseconds per millisecond


def ensure_loopback(url: str) -> str:
    host = urlparse(url).hostname or ""
    if host == "localhost":
        return url.rstrip("/")
    try:
        if ipaddress.ip_address(host).is_loopback:
            return url.rstrip("/")
    except ValueError:
        pass
    raise JarvisError.of(
        ErrorCode.POLICY_VIOLATION,
        f"Refusing non-local model server address: {host or url}",
        hint="JARVIS only talks to a model server on this computer.",
    )


def _error_from(status: int, message: str, model: str | None = None) -> JarvisError:
    low = message.lower()
    if status == 404 or "not found" in low:
        return JarvisError.of(
            ErrorCode.NOT_FOUND,
            f"Model {model or ''} is not installed.".replace("  ", " "),
            hint="Download it from the Models page.",
            detail=message,
        )
    if "memory" in low or "out of memory" in low or "insufficient" in low:
        return JarvisError.of(
            ErrorCode.RESOURCE_LIMIT,
            "Not enough memory to run this model right now.",
            hint="Close memory-heavy apps or switch to the Fast profile.",
            detail=message,
        )
    return JarvisError.of(
        ErrorCode.EXTERNAL, f"The model server reported an error: {message[:200]}", retryable=True
    )


def _usage(d: dict[str, Any]) -> Usage:
    return Usage(
        prompt_tokens=int(d.get("prompt_eval_count") or 0),
        completion_tokens=int(d.get("eval_count") or 0),
        load_ms=(d.get("load_duration") or 0) / _NS,
        prompt_eval_ms=(d.get("prompt_eval_duration") or 0) / _NS,
        eval_ms=(d.get("eval_duration") or 0) / _NS,
        total_ms=(d.get("total_duration") or 0) / _NS,
    )


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class OllamaProvider(ProviderBase):
    id = "ollama"

    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        *,
        request_timeout: float = 600.0,
        transport: httpx.AsyncBaseTransport | None = None,  # tests inject a mock transport
    ) -> None:
        self.base_url = ensure_loopback(base_url)
        self._timeout = httpx.Timeout(connect=3.0, read=request_timeout, write=30.0, pool=5.0)
        # trust_env=False: never route model traffic through a system proxy.
        self._client = httpx.AsyncClient(
            base_url=self.base_url, timeout=self._timeout, trust_env=False, transport=transport
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    # -- helpers ------------------------------------------------------------------------
    async def _json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float | None = 15.0,
    ) -> Any:
        try:
            resp = await self._client.request(method, path, json=body, timeout=timeout)
        except httpx.ConnectError as exc:
            raise self._unavailable() from exc
        except httpx.TimeoutException as exc:
            raise JarvisError.of(
                ErrorCode.TIMEOUT, "The model server did not respond in time.", retryable=True
            ) from exc
        if resp.status_code >= 400:
            raise _error_from(resp.status_code, _error_text(resp), (body or {}).get("model"))
        return resp.json() if resp.content else None

    @staticmethod
    def _unavailable() -> JarvisError:
        return JarvisError.of(
            ErrorCode.UNAVAILABLE,
            "The local AI engine (Ollama) is not running.",
            hint="Start it from the Models page, or install Ollama.",
            retryable=True,
        )

    # -- status ---------------------------------------------------------------------------
    async def health(self) -> ProviderHealth:
        try:
            data = await self._json("GET", "/api/version", timeout=3.0)
            return ProviderHealth(provider=self.id, status="running", version=data.get("version"))
        except JarvisError as exc:
            status = "stopped" if exc.code is ErrorCode.UNAVAILABLE else "error"
            return ProviderHealth(provider=self.id, status=status, detail=exc.info.message)

    async def list_models(self) -> list[ModelInfo]:
        data = await self._json("GET", "/api/tags")
        out = []
        for m in data.get("models", []):
            det = m.get("details") or {}
            out.append(
                ModelInfo(
                    name=m["name"],
                    size_bytes=int(m.get("size") or 0),
                    family=det.get("family"),
                    parameter_size=det.get("parameter_size"),
                    quantization=det.get("quantization_level"),
                    modified_at=_parse_time(m.get("modified_at")),
                )
            )
        return out

    async def show(self, model: str) -> ModelInfo:
        data = await self._json("POST", "/api/show", {"model": model})
        det = data.get("details") or {}
        info = data.get("model_info") or {}
        ctx = next((v for k, v in info.items() if k.endswith(".context_length")), None)
        return ModelInfo(
            name=model,
            family=det.get("family"),
            parameter_size=det.get("parameter_size"),
            quantization=det.get("quantization_level"),
            capabilities=list(data.get("capabilities") or []),
            context_length=int(ctx) if ctx else None,
            modified_at=_parse_time(data.get("modified_at")),
        )

    async def loaded(self) -> list[LoadedModel]:
        data = await self._json("GET", "/api/ps")
        return [
            LoadedModel(
                name=m["name"],
                size_bytes=int(m.get("size") or 0),
                size_vram_bytes=int(m.get("size_vram") or 0),
                expires_at=_parse_time(m.get("expires_at")),
                context_length=m.get("context_length"),
            )
            for m in data.get("models", [])
        ]

    # -- generation -----------------------------------------------------------------------
    def _chat_body(self, req: ChatRequest, stream: bool) -> dict[str, Any]:
        msgs = []
        for m in req.messages:
            item: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.images:
                item["images"] = m.images
            if m.tool_calls:
                item["tool_calls"] = [
                    {"function": {"name": c.name, "arguments": c.arguments}} for c in m.tool_calls
                ]
            if m.tool_name:
                item["tool_name"] = m.tool_name
            msgs.append(item)
        body: dict[str, Any] = {"model": req.model, "messages": msgs, "stream": stream}
        opts = req.options.model_dump(exclude_none=True)
        if opts:
            body["options"] = opts
        if req.tools:
            body["tools"] = req.tools
        if req.format is not None:
            body["format"] = req.format
        if req.keep_alive is not None:
            body["keep_alive"] = req.keep_alive
        if req.think is not None:
            body["think"] = req.think
        return body

    async def stream(self, req: ChatRequest) -> AsyncIterator[ChatChunk]:  # type: ignore[override]
        body = self._chat_body(req, stream=True)
        try:
            async with self._client.stream("POST", "/api/chat", json=body) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    raise _error_from(resp.status_code, _error_text(resp), req.model)
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise _error_from(500, str(data["error"]), req.model)
                    msg = data.get("message") or {}
                    done = bool(data.get("done"))
                    yield ChatChunk(
                        content=msg.get("content") or "",
                        thinking=msg.get("thinking") or "",
                        tool_calls=merge_tool_calls(msg.get("tool_calls")),
                        done=done,
                        done_reason=data.get("done_reason"),
                        usage=_usage(data) if done else None,
                    )
                    if done:
                        return
        except httpx.ConnectError as exc:
            raise self._unavailable() from exc
        except httpx.ReadTimeout as exc:
            raise JarvisError.of(
                ErrorCode.TIMEOUT, "The model stopped responding.", retryable=True
            ) from exc
        except httpx.TransportError as exc:  # the server went away mid-answer (crash, closed)
            # Phase 17 fault injection: this used to surface as "Something went wrong
            # (RemoteProtocolError)" and was logged as a JARVIS crash.
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE,
                "The local AI engine (Ollama) stopped while answering.",
                hint="It may have closed or run out of memory. Start it again from the Models "
                "page if needed, then press Regenerate.",
                retryable=True,
            ) from exc

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        data = await self._json(
            "POST", "/api/embed", {"model": model, "input": texts}, timeout=120.0
        )
        return data.get("embeddings") or []

    async def pull(self, model: str) -> AsyncIterator[PullProgress]:  # type: ignore[override]
        """Stream download progress. Cancelling closes the connection; Ollama keeps the
        partial blobs, so a later pull resumes where it stopped."""
        try:
            async with self._client.stream(
                "POST",
                "/api/pull",
                json={"model": model, "stream": True},
                timeout=httpx.Timeout(connect=3.0, read=180.0, write=30.0, pool=5.0),
            ) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    raise _error_from(resp.status_code, _error_text(resp), model)
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise JarvisError.of(
                            ErrorCode.EXTERNAL, f"Download failed: {data['error']}", retryable=True
                        )
                    yield PullProgress(
                        status=data.get("status", ""),
                        completed=int(data.get("completed") or 0),
                        total=int(data.get("total") or 0),
                    )
        except httpx.ConnectError as exc:
            raise self._unavailable() from exc
        except httpx.ReadTimeout as exc:
            raise JarvisError.of(
                ErrorCode.TIMEOUT,
                "The download stalled for 3 minutes.",
                hint="Check the internet connection and retry; it resumes.",
                retryable=True,
            ) from exc

    async def delete(self, model: str) -> None:
        await self._json("DELETE", "/api/delete", {"model": model})

    async def unload(self, model: str) -> None:
        """keep_alive=0 with no prompt unloads the model from memory."""
        await self._json("POST", "/api/generate", {"model": model, "keep_alive": 0}, timeout=30.0)


def _error_text(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("error") or resp.text)
    except (ValueError, AttributeError):
        return resp.text or f"HTTP {resp.status_code}"
