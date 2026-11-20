"""Cancellation NFR-PERF-008: generation stops ≤ 1 s; tasks reach a terminal state ≤ 3 s,
including a task running a child process (its whole process tree is killed)."""

from __future__ import annotations

import asyncio
import sys
import time

import psutil
import pytest

from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.contracts.llm import ChatMessage, ChatRequest, GenerationOptions
from jarvis.contracts.tasks import TaskSpec, TaskState
from jarvis.core.procs import ProcessSupervisor

MODEL = "qwen3:4b-instruct"


@pytest.mark.timing
async def test_task_with_child_process_cancels_within_3_s(manager) -> None:
    procs = ProcessSupervisor()
    started = asyncio.Event()
    child = {}

    async def long_job(ctx):
        argv = [sys.executable, "-c", "import time\nwhile True: time.sleep(0.1)"]
        job = asyncio.ensure_future(procs.run(argv, timeout=None))
        for _ in range(100):
            kids = psutil.Process().children(recursive=True)
            if kids:
                child["pids"] = [k.pid for k in kids]
                started.set()
                break
            await asyncio.sleep(0.05)
        return await job

    handle = await manager.submit(TaskSpec(kind="perf.child", title="Long child process"), long_job)
    await asyncio.wait_for(started.wait(), 10)
    t0 = time.perf_counter()
    snap = await handle.cancel()
    await asyncio.wait_for(handle.wait(), 3.0)
    elapsed = time.perf_counter() - t0
    await asyncio.sleep(0.3)
    alive = [
        p for p in child["pids"] if psutil.pid_exists(p) and psutil.Process(p).status() != "zombie"
    ]
    print(
        f"\nPERF cancel: task with a child process terminal in {elapsed:.2f} s; children left {alive}"
    )
    assert manager.get(handle.id).status == TaskState.CANCELLED, snap
    assert elapsed <= 3.0 and not alive
    await procs.shutdown()


@pytest.mark.live_ollama
@pytest.mark.timing
async def test_generation_stops_within_1_s() -> None:
    provider = OllamaProvider()
    try:
        if (await provider.health()).status != "running" or MODEL not in {
            m.name for m in await provider.list_models()
        }:
            pytest.skip(f"Ollama is not running or {MODEL} is not installed")
        req = ChatRequest(model=MODEL, think=False, options=GenerationOptions(num_predict=2000),
                          messages=[ChatMessage(role="user", content="Write a long story about a lighthouse.")])  # fmt: skip
        tokens = 0

        async def consume() -> None:
            nonlocal tokens
            async for chunk in provider.stream(req):
                if chunk.content:
                    tokens += 1

        task = asyncio.create_task(consume())
        while tokens < 20:
            await asyncio.sleep(0.02)
            assert not task.done(), "the answer ended before it could be stopped"
        t0 = time.perf_counter()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        stop_s = time.perf_counter() - t0
        # The server stopped too: a new short request is answered at once, not queued behind
        # the abandoned story (Ollama runs one request at a time here).
        t1 = time.perf_counter()
        short = ChatRequest(model=MODEL, think=False, options=GenerationOptions(num_predict=5),
                            messages=[ChatMessage(role="user", content="Say OK.")])  # fmt: skip
        first = None
        async for chunk in provider.stream(short):
            if first is None and chunk.content:
                first = time.perf_counter() - t1
        print(f"\nPERF stop generation: {stop_s * 1000:.0f} ms after {tokens} tokens; next request's "
              f"first token {first:.2f} s")  # fmt: skip
        assert stop_s <= 1.0, f"{stop_s:.2f} s (NFR-PERF-008: ≤ 1 s)"
        assert first is not None and first < 3.0, "the server kept generating the cancelled answer"
    finally:
        await provider.aclose()
