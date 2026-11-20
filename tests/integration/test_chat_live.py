"""ConversationService against the real local Ollama server (marker ``live_ollama``).

Skipped with a reason when Ollama is not running or the Balanced model is not installed. Uses
the real free-memory check: if this laptop cannot fit the model right now the test is skipped
with the real message instead of pretending.

Prints measured timings (``-s`` to see them); docs/06 §0 records the numbers.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest

from jarvis.brain.catalog import load_catalog
from jarvis.brain.model_manager import ModelManager
from jarvis.brain.providers.fake import FakeRuntime
from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.chat.service import ConversationService
from jarvis.contracts.errors import ErrorCode
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.data.repos.conversations import ConversationRepository
from jarvis.data.repos.models import ModelRepository
from jarvis.tasks.manager import TaskManager

pytestmark = [pytest.mark.integration, pytest.mark.live_ollama, pytest.mark.slow]
CATALOG = Path(__file__).resolve().parents[2] / "config" / "model_catalog.toml"
MODEL = "qwen3:4b-instruct"


@pytest.fixture
async def live(paths: AppPaths, db: Database):
    provider = OllamaProvider()
    if (await provider.health()).status != "running" or MODEL not in {
        m.name for m in await provider.list_models()
    }:
        await provider.aclose()
        pytest.skip(f"Ollama is not running or {MODEL} is not installed")
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    events: list = []
    bus.subscribe("chat.*", events.append)
    store = SettingsStore(paths.settings_file)
    store.load()
    store.update({"models": {"profiles": {"balanced": MODEL, "fast": "qwen3:1.7b"}}})
    tasks = TaskManager(bus, None)
    await tasks.start()
    caps = CapabilityRegistry(bus)
    models = ModelManager(provider, FakeRuntime("running"), load_catalog(CATALOG), ModelRepository(db),
                          tasks, store, caps, bus, paths.models)  # fmt: skip
    chat = ConversationService(ConversationRepository(db), models, tasks, bus, store, caps)
    chat.idle_delay_s = 0.2
    await chat.start()
    await models.refresh()
    for _ in range(20):
        await asyncio.sleep(0)
    assert caps.get("chat").status is CapabilityStatus.AVAILABLE
    yield chat, events
    chat.close()
    await tasks.shutdown()
    await provider.aclose()


async def _wait(pred, timeout: float) -> None:
    end = time.monotonic() + timeout
    while not pred():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.02)


async def _finish(chat, cid: str, timeout: float = 180):
    await _wait(lambda: not chat.is_busy(cid), timeout)
    msgs = await chat.messages(cid)
    last = msgs[-1]
    if (
        last.status == "error"
        and last.metadata.get("error", {}).get("code") == ErrorCode.RESOURCE_LIMIT.value
    ):
        pytest.skip(f"not enough free memory right now: {last.metadata['error']['message']}")
    return last


async def test_live_answer_follow_up_title_and_stop(live) -> None:
    chat, events = live
    conv = await chat.create()
    # 1. A factual answer (the model may need loading: this is the cold-ish turn).
    await chat.send(conv.id, "What is the capital of France? Answer in one short sentence.")
    first = await _finish(chat, conv.id)
    assert first.status == "complete", first.metadata
    assert "paris" in first.content.lower()
    # 2. A follow-up that only works if history is sent (warm turn, prompt cache reused).
    await chat.send(conv.id, "And what river runs through it? One short sentence.")
    second = await _finish(chat, conv.id)
    assert second.status == "complete" and "seine" in second.content.lower()
    # 3. Auto-title once idle.
    await _wait(lambda: any(e.topic == "chat.conversation.updated" and e.payload.get("title") not in (None, "", "New conversation")
                            for e in events), 120)  # fmt: skip
    title = (await chat.get(conv.id)).title
    assert title and title != "New conversation"
    # 4. Stop a long answer mid-stream.
    started = await chat.send(conv.id, "Write a 600-word essay about the history of Paris.")
    # Wait for a token of *this* answer (Phase 17: tokens of the previous answer could satisfy
    # a "last 5 events" check, and with the model still reloading the stop came before any word).
    await _wait(lambda: any(e.topic == "chat.token" and e.payload.get("message_id") == started.assistant_message_id
                            for e in events), 120)  # fmt: skip
    await asyncio.sleep(1.0)
    t0 = time.perf_counter()
    assert await chat.stop(conv.id)
    third = await _finish(chat, conv.id, timeout=10)
    stop_ms = (time.perf_counter() - t0) * 1000
    assert third.status == "cancelled" and third.content
    assert stop_ms < 2000, f"stop took {stop_ms:.0f} ms"
    print(
        f"\nLIVE {MODEL}: turn1 first token {first.metadata['first_token_ms']} ms "
        f"({first.metadata['tokens_per_second']} tok/s); turn2 first token "
        f"{second.metadata['first_token_ms']} ms ({second.metadata['tokens_per_second']} tok/s); "
        f"title {title!r}; stop {stop_ms:.0f} ms"
    )
