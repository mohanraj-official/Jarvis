"""Provider contract suite (FR-BRN-001): every LLMProvider must pass these tests.

Runs against the deterministic FakeProvider always, and against the real Ollama server when
it is running and has a small model installed (marker ``live_ollama``; skipped with a reason
otherwise).
"""

from __future__ import annotations

import asyncio
import time

import pytest
from pydantic import BaseModel

from jarvis.brain.providers.base import LLMProvider
from jarvis.brain.providers.fake import FakeProvider
from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import ChatMessage, ChatRequest, GenerationOptions, ToolFunctionCall

LIVE_MODELS = {"ollama-fast": "qwen3:1.7b", "ollama-balanced": "qwen3:4b-instruct"}


class Verdict(BaseModel):
    sentiment: str
    confident: bool


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get the current weather for a city",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "required": ["city"],
            },
        },
    }
]


async def _live(model: str) -> OllamaProvider | None:
    p = OllamaProvider()
    if (await p.health()).status != "running" or model not in {
        m.name for m in await p.list_models()
    }:
        await p.aclose()
        return None
    return p


@pytest.fixture(
    params=["fake", *(pytest.param(k, marks=pytest.mark.live_ollama) for k in LIVE_MODELS)]
)
async def subject(request):
    if request.param == "fake":

        def respond(req: ChatRequest):
            if req.tools:
                return [ToolFunctionCall(name="get_weather", arguments={"city": "Chennai"})]
            if req.format is not None:
                return '{"sentiment": "positive", "confident": true}'
            if "Count" in req.messages[-1].content:
                return "one two three four five six seven eight nine ten " * 20
            return "The sky is blue because of Rayleigh scattering"

        fake = FakeProvider(
            models={"fake:small": ["completion", "tools"]}, token_delay=0.01, responder=respond
        )
        yield fake, "fake:small"
        return
    model = LIVE_MODELS[request.param]
    p = await _live(model)
    if p is None:
        pytest.skip(f"Ollama is not running or {model} is not installed")
    yield p, model
    await p.aclose()


def _req(model: str, text: str, **kw) -> ChatRequest:
    think = kw.pop("think", False if model.startswith("qwen3") else None)
    return ChatRequest(
        model=model,
        messages=[ChatMessage(role="user", content=text)],
        options=GenerationOptions(num_predict=kw.pop("n", 48), temperature=0, seed=1, num_thread=4),
        think=think,
        **kw,
    )


async def test_health_and_listing(subject) -> None:
    p, model = subject
    assert isinstance(p, LLMProvider)
    assert (await p.health()).status == "running"
    assert model in {m.name for m in await p.list_models()}
    assert (await p.show(model)).capabilities


async def test_chat_returns_text_and_usage(subject) -> None:
    p, model = subject
    resp = await p.chat(_req(model, "In one short sentence: why is the sky blue?"))
    assert resp.message.content.strip()
    assert resp.usage.completion_tokens > 0
    assert resp.first_token_ms is not None


async def test_structured_output_validates(subject) -> None:
    p, model = subject
    out = await p.structured(
        _req(
            model,
            "Classify: 'I love this phone, it is great.' Give sentiment and confidence.",
            n=60,
        ),
        Verdict,
    )
    assert isinstance(out, Verdict) and out.sentiment


async def test_native_tool_call(subject) -> None:
    p, model = subject
    caps = (await p.show(model)).capabilities
    if "tools" not in caps:
        pytest.skip(f"{model} has no native tool calling")
    resp = await p.tool_call(
        _req(model, "What's the weather in Chennai right now?", tools=TOOLS, n=80), native=True
    )
    assert resp.message.tool_calls, f"no tool call; answered: {resp.message.content[:200]}"
    call = resp.message.tool_calls[0]
    assert call.name == "get_weather" and "chennai" in str(call.arguments).lower()


async def test_stream_cancellation_is_fast(subject) -> None:
    p, model = subject
    started = asyncio.Event()

    async def consume() -> None:
        async for chunk in p.stream(
            _req(model, "Count from 1 to 500, one number per line.", n=800)
        ):
            if chunk.content:
                started.set()

    task = asyncio.create_task(consume())
    await asyncio.wait_for(started.wait(), 120)
    t0 = time.perf_counter()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.perf_counter() - t0 < 1.0  # FR-BRN-005


async def test_unknown_model_is_not_found(subject) -> None:
    p, _ = subject
    with pytest.raises(JarvisError) as err:
        await p.chat(_req("definitely-missing:9b", "hi"))
    assert err.value.code is ErrorCode.NOT_FOUND


# -- generic behaviour (fake only) ---------------------------------------------------------
async def test_structured_repairs_once_then_fails() -> None:
    p = FakeProvider(["not json at all", '{"sentiment": "neutral", "confident": false}'])
    out = await p.structured(_req("fake:small", "x"), Verdict)
    assert out.sentiment == "neutral"
    assert "not valid JSON" in p.requests[1].messages[-1].content  # error fed back

    p2 = FakeProvider(["nope", "still nope"])
    with pytest.raises(JarvisError) as err:
        await p2.structured(_req("fake:small", "x"), Verdict)
    assert err.value.code is ErrorCode.VALIDATION


async def test_structured_tolerates_code_fences() -> None:
    p = FakeProvider(['```json\n{"sentiment": "positive", "confident": true}\n```'])
    assert (await p.structured(_req("fake:small", "x"), Verdict)).confident is True


async def test_tool_call_fallback_uses_json_plan_and_drops_unknown_tools() -> None:
    p = FakeProvider([
        '{"tool_calls": [{"name": "get_weather", "arguments": {"city": "Pune"}},'
        ' {"name": "rm_rf", "arguments": {}}], "answer": null}'
    ])  # fmt: skip
    resp = await p.tool_call(_req("fake:small", "weather in Pune?", tools=TOOLS), native=False)
    assert [c.name for c in resp.message.tool_calls] == ["get_weather"]
    sent = p.requests[0]
    assert sent.tools == [] and "get_weather" in sent.messages[0].content
    assert sent.format is not None
