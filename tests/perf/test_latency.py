"""Latency NFRs: hotkey to floating window (NFR-PERF-003, SC-01) and first token from the
warm Balanced model (NFR-PERF-007)."""

from __future__ import annotations

import ctypes
import time
from pathlib import Path

import pytest
import win32gui
from app_process import launch, session_locked

from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.contracts.llm import ChatMessage, ChatRequest, GenerationOptions

MODEL = "qwen3:4b-instruct"
VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "f12": 0x7B}


@pytest.mark.live_desktop
@pytest.mark.timing
@pytest.mark.slow
def test_hotkey_to_floating_window(tmp_path: Path) -> None:
    if session_locked():
        pytest.skip("the Windows session is locked")
    with launch(tmp_path) as app:
        app.wait_ready()
        time.sleep(2)
        user32 = ctypes.windll.user32
        times = []
        for _ in range(3):
            title = next((t for t in app.windows() if "Floating" in t), None)
            if title and win32gui.IsWindowVisible(app.windows()[title]):  # hide it again first
                for k in ("ctrl", "alt", "shift", "f12"):
                    user32.keybd_event(VK[k], 0, 0, 0)
                for k in ("f12", "shift", "alt", "ctrl"):
                    user32.keybd_event(VK[k], 0, 2, 0)
                time.sleep(0.5)
            t0 = time.perf_counter()
            for k in ("ctrl", "alt", "shift", "f12"):
                user32.keybd_event(VK[k], 0, 0, 0)
            for k in ("f12", "shift", "alt", "ctrl"):
                user32.keybd_event(VK[k], 0, 2, 0)
            latency = None
            while time.perf_counter() - t0 < 3:
                wins = app.windows()
                name = next((t for t in wins if "Floating" in t), None)
                if name and win32gui.IsWindowVisible(wins[name]):
                    latency = time.perf_counter() - t0
                    break
                time.sleep(0.005)
            assert latency is not None, "the floating window did not appear"
            times.append(latency * 1000)
            time.sleep(0.5)
        print(f"\nPERF hotkey -> floating window visible: {[round(t) for t in times]} ms")
    assert max(times) <= 300, f"{max(times):.0f} ms (NFR-PERF-003: ≤ 300 ms)"


@pytest.mark.live_ollama
@pytest.mark.timing
async def test_first_token_warm_balanced_model() -> None:
    provider = OllamaProvider()
    try:
        if (await provider.health()).status != "running" or MODEL not in {
            m.name for m in await provider.list_models()
        }:
            pytest.skip(f"Ollama is not running or {MODEL} is not installed")
        prompt = [ChatMessage(role="system", content="You are JARVIS, a helpful assistant."),
                  ChatMessage(role="user", content="In two sentences, why is the sky blue?")]  # fmt: skip
        req = ChatRequest(model=MODEL, messages=prompt, think=False,
                          options=GenerationOptions(num_predict=40, temperature=0.2))  # fmt: skip
        async for _ in provider.stream(req):  # warm-up: load the model
            pass
        firsts = []
        for _ in range(3):
            t0 = time.perf_counter()
            first = None
            async for chunk in provider.stream(req):
                if first is None and chunk.content:
                    first = time.perf_counter() - t0
            firsts.append(first)
        print(f"\nPERF first token (warm {MODEL}, short prompt): {[round(f, 2) for f in firsts]} s")
        assert max(firsts) <= 4.0, f"{max(firsts):.2f} s (NFR-PERF-007: ≤ 4 s)"
    finally:
        await provider.aclose()
