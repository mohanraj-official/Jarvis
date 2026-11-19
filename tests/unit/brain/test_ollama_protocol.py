"""OllamaProvider wire protocol against a scripted HTTP transport (no real server)."""

from __future__ import annotations

import json

import httpx
import pytest

from jarvis.brain.providers.ollama import OllamaProvider, ensure_loopback
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import ChatMessage, ChatRequest, GenerationOptions

pytestmark = pytest.mark.unit


def ndjson(*objs: dict) -> bytes:
    return b"\n".join(json.dumps(o).encode() for o in objs) + b"\n"


def provider(handler) -> OllamaProvider:
    return OllamaProvider("http://127.0.0.1:11434", transport=httpx.MockTransport(handler))


def req(**kw) -> ChatRequest:
    return ChatRequest(model="m:1", messages=[ChatMessage(role="user", content="hi")], **kw)


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"]
)
def test_loopback_allowed(url: str) -> None:
    assert ensure_loopback(url)


@pytest.mark.parametrize(
    "url", ["http://192.168.1.5:11434", "http://example.com:11434", "http://0.0.0.0:1"]
)
def test_remote_hosts_refused(url: str) -> None:
    with pytest.raises(JarvisError) as err:
        OllamaProvider(url)
    assert err.value.code is ErrorCode.POLICY_VIOLATION


async def test_stream_parses_tokens_tool_calls_and_usage() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=ndjson(
            {"message": {"role": "assistant", "content": "Hel"}, "done": False},
            {"message": {"role": "assistant", "content": "lo", "thinking": ""}, "done": False},
            {"message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "fs.list", "arguments": {"path": "C:/x"}}}]}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
             "prompt_eval_count": 12, "eval_count": 20, "load_duration": 2_000_000_000,
             "prompt_eval_duration": 500_000_000, "eval_duration": 4_000_000_000,
             "total_duration": 7_000_000_000},
        ))  # fmt: skip

    p = provider(handler)
    r = req(options=GenerationOptions(num_thread=4, num_ctx=4096), keep_alive="10m", think=False,
            format={"type": "object"}, tools=[{"type": "function", "function": {"name": "fs.list"}}])  # fmt: skip
    resp = await p.chat(r)
    assert resp.message.content == "Hello"
    assert resp.message.tool_calls[0].name == "fs.list"
    assert resp.message.tool_calls[0].arguments == {"path": "C:/x"}
    assert resp.usage.completion_tokens == 20 and resp.usage.load_ms == 2000
    assert resp.usage.tokens_per_second == pytest.approx(5.0)
    assert resp.first_token_ms is not None
    body = seen["body"]
    assert body["stream"] is True and body["think"] is False and body["keep_alive"] == "10m"
    assert body["options"] == {"num_thread": 4, "num_ctx": 4096}
    assert (
        body["format"] == {"type": "object"} and body["tools"][0]["function"]["name"] == "fs.list"
    )


async def test_think_omitted_when_unspecified() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=ndjson({"message": {"content": "x"}, "done": True}))

    await provider(handler).chat(req())
    assert "think" not in seen["body"] and "options" not in seen["body"]


@pytest.mark.parametrize(
    "status,message,code",
    [
        (404, "model 'm:1' not found", ErrorCode.NOT_FOUND),
        (
            500,
            "model requires more system memory (5.1 GiB) than is available (3.0 GiB)",
            ErrorCode.RESOURCE_LIMIT,
        ),
        (500, "something odd", ErrorCode.EXTERNAL),
    ],
)
async def test_error_mapping(status: int, message: str, code: ErrorCode) -> None:
    p = provider(lambda r: httpx.Response(status, json={"error": message}))
    with pytest.raises(JarvisError) as err:
        await p.chat(req())
    assert err.value.code is code


async def test_error_line_inside_stream() -> None:
    p = provider(lambda r: httpx.Response(200, content=ndjson({"error": "out of memory"})))
    with pytest.raises(JarvisError) as err:
        await p.chat(req())
    assert err.value.code is ErrorCode.RESOURCE_LIMIT


async def test_connection_refused_is_unavailable_and_health_says_stopped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    p = provider(handler)
    with pytest.raises(JarvisError) as err:
        await p.chat(req())
    assert err.value.code is ErrorCode.UNAVAILABLE
    health = await p.health()
    assert health.status == "stopped"


async def test_list_show_ps_parsing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:4b", "size": 2_500_000_000,
                "details": {"family": "qwen3", "parameter_size": "4.0B", "quantization_level": "Q4_K_M"}}]})  # fmt: skip
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools", "thinking"],
                "details": {"family": "qwen3"}, "model_info": {"qwen3.context_length": 40960}})  # fmt: skip
        if request.url.path == "/api/ps":
            return httpx.Response(
                200, json={"models": [{"name": "qwen3:4b", "size": 3_000_000_000, "size_vram": 0}]}
            )
        return httpx.Response(404)

    p = provider(handler)
    models = await p.list_models()
    assert models[0].name == "qwen3:4b" and models[0].quantization == "Q4_K_M"
    info = await p.show("qwen3:4b")
    assert "thinking" in info.capabilities and info.context_length == 40960
    loaded = await p.loaded()
    assert loaded[0].size_bytes == 3_000_000_000


async def test_pull_progress_and_failure() -> None:
    def ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=ndjson(
            {"status": "pulling manifest"},
            {"status": "pulling abc", "total": 100, "completed": 40},
            {"status": "pulling abc", "total": 100, "completed": 100},
            {"status": "success"},
        ))  # fmt: skip

    steps = [p async for p in provider(ok).pull("qwen3:4b")]
    assert steps[1].fraction == pytest.approx(0.4) and steps[-1].status == "success"

    bad = provider(
        lambda r: httpx.Response(
            200, content=ndjson({"status": "pulling"}, {"error": "network down"})
        )
    )
    with pytest.raises(JarvisError) as err:
        async for _ in bad.pull("qwen3:4b"):
            pass
    assert err.value.code is ErrorCode.EXTERNAL and err.value.info.retryable


async def test_unload_sends_keep_alive_zero() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(path=request.url.path, body=json.loads(request.content))
        return httpx.Response(200, json={"done": True})

    await provider(handler).unload("qwen3:4b")
    assert seen == {"path": "/api/generate", "body": {"model": "qwen3:4b", "keep_alive": 0}}
