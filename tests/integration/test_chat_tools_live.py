"""The real Balanced model using tools (marker live_ollama), routed by the Phase 14
orchestrator: SC-05 and SC-03 on a temporary folder, with the real executor, permission engine, approvals (answered by a scripted user) and
undo journal. Skips with a reason when Ollama or the model is missing, or memory is short."""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

import pytest

from jarvis.agents.single_loop import ToolLoop
from jarvis.brain.catalog import load_catalog
from jarvis.brain.model_manager import ModelManager
from jarvis.brain.providers.fake import FakeRuntime
from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.chat.service import ConversationService
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.data.repos.conversations import ConversationRepository
from jarvis.data.repos.models import ModelRepository
from jarvis.data.repos.tasks import TaskRepository
from jarvis.integrations.browser import BrowserService, browsers_installed
from jarvis.security.service import SecurityService
from jarvis.security.web_policy import WebPolicy
from jarvis.tasks.manager import TaskManager
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.limits import Limits
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.undo import UndoStore

pytestmark = [pytest.mark.integration, pytest.mark.live_ollama, pytest.mark.slow]
CATALOG = Path(__file__).resolve().parents[2] / "config" / "model_catalog.toml"
MODEL = "qwen3:4b-instruct"


class Env:
    pass


@pytest.fixture
async def live(paths: AppPaths, db: Database, tmp_path: Path):
    provider = OllamaProvider()
    if (await provider.health()).status != "running" or MODEL not in {
        m.name for m in await provider.list_models()
    }:
        await provider.aclose()
        pytest.skip(f"Ollama is not running or {MODEL} is not installed")
    e = Env()
    e.bus = EventBus()
    e.bus.attach_loop(asyncio.get_running_loop())
    e.answers: list[str] = []
    e.requests: list[dict] = []
    store = SettingsStore(paths.settings_file)
    store.load()
    store.update({"models": {"profiles": {"balanced": MODEL, "fast": "qwen3:1.7b"}}})
    e.tasks = TaskManager(e.bus, TaskRepository(db))
    await e.tasks.start()
    caps = CapabilityRegistry(e.bus)
    models = ModelManager(provider, FakeRuntime("running"), load_catalog(CATALOG), ModelRepository(db),
                          e.tasks, store, caps, e.bus, paths.models)  # fmt: skip
    e.sec = SecurityService(db, e.bus, paths)
    await e.sec.start()
    e.home = tmp_path / "JarvisTest"
    e.home.mkdir()
    await e.sec.add_workspace(str(e.home), "read_write", "JarvisTest")
    limits = Limits()
    e.undo = UndoStore(db)
    registry = ToolRegistry(
        builtin_tools(limits, e.sec.guard.is_sensitive, undo=e.undo, guard=e.sec.guard)
    )
    store.update({"browser": {"headless": True}})
    e.browser = BrowserService(tmp_path / "browser_profile", store, WebPolicy(), e.bus)
    if browsers_installed():
        for tool in web_tools(e.browser, tmp_path / "shots", tmp_path / "dl"):
            registry.register(tool)
    executor = ToolExecutor(registry, e.sec.permissions, e.sec.guard, e.sec.approvals, e.sec.audit,
                            e.sec.calls, e.sec.grant_repo, e.tasks, e.bus, caps, limits)  # fmt: skip
    e.chat = ConversationService(ConversationRepository(db), models, e.tasks, e.bus, store, caps)
    e.chat.idle_delay_s = 600
    e.chat.tools = ToolLoop(executor, registry, e.sec)
    caps.set("system_agent", CapabilityStatus.AVAILABLE, "live test")
    caps.set("browser", CapabilityStatus.AVAILABLE, "live test")
    # Phase 14: the scenarios run through the orchestrator exactly as in the app
    from test_orchestrator import all_tool_names

    from jarvis.services import build_orchestrator

    e.orc = build_orchestrator(paths, registry, e.chat, models, e.tasks, e.bus, e.sec, caps, store,
                               known_tools=all_tool_names())  # fmt: skip
    e.chat.orchestrator = e.orc
    await e.chat.start()
    await models.refresh()
    e.steps = []
    real_stream = provider.stream

    async def timed_stream(req):  # per-step timing for the record (docs/06)
        t0 = time.perf_counter()
        calls = []
        async for chunk in real_stream(req):
            calls += [c.name for c in chunk.tool_calls]
            if chunk.done and chunk.usage:
                u = chunk.usage
                e.steps.append({
                    "prompt_tokens": u.prompt_tokens, "prompt_s": round(u.prompt_eval_ms / 1000, 1),
                    "gen_tokens": u.completion_tokens, "gen_s": round(u.eval_ms / 1000, 1),
                    "wall_s": round(time.perf_counter() - t0, 1), "tools": len(req.tools), "calls": calls,
                })  # fmt: skip
            yield chunk

    provider.stream = timed_stream

    e.auto_allow = False
    e.sec.approvals.timeout_s = 30  # an unanswered approval must not stall a test for 5 min

    def on_request(ev) -> None:
        e.requests.append(ev.payload)
        answer = e.answers.pop(0) if e.answers else ("allow_once" if e.auto_allow else None)
        if answer:
            asyncio.get_running_loop().call_soon(e.sec.approvals.resolve, ev.payload["id"], answer)

    e.bus.subscribe("approval.requested", on_request)
    yield e
    e.chat.close()
    await e.browser.close()
    await e.tasks.shutdown()
    await provider.aclose()


async def ask(e, text: str, timeout: float = 420):
    conv = await e.chat.create()
    t0 = time.perf_counter()
    await e.chat.send(conv.id, text)
    while e.chat.is_busy(conv.id):
        if time.perf_counter() - t0 > timeout:
            raise AssertionError("turn did not finish")
        await asyncio.sleep(0.1)
    msg = (await e.chat.messages(conv.id))[-1]
    if msg.status == "error" and "memory" in str(msg.metadata.get("error", "")):
        pytest.skip(msg.metadata["error"]["message"])
    return msg, time.perf_counter() - t0


async def test_live_sc05_disk_and_ram(live) -> None:
    msg, secs = await ask(live, "How much disk space and RAM am I using?")
    tools = [a["tool"] for a in msg.metadata.get("actions", [])]
    print(f"\nLIVE SC-05: {secs:.1f} s, tools {tools}, answer: {msg.content[:160]!r}")
    assert msg.status == "complete" and "sys.info" in tools
    assert re.search(r"\d+(\.\d+)?\s*GB", msg.content), msg.content
    assert live.requests == []


async def test_live_sc03_organise_by_type(live) -> None:
    folder = live.home / "Downloads"
    folder.mkdir()
    for name in ("report.pdf", "invoice.pdf", "photo.jpg", "screen.png", "notes.txt"):
        (folder / name).write_text(name, encoding="utf-8")
    live.auto_allow = True  # approve what the model asks; the requests are checked below
    msg, secs = await ask(live, f"Organise the files in {folder} into subfolders by file type.")
    actions = msg.metadata.get("actions", [])
    print(f"\nLIVE SC-03: {secs:.1f} s, actions {[(a['tool'], a['status']) for a in actions]}, "
          f"answer: {msg.content[:160]!r}")  # fmt: skip
    files = sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())
    print(f"LIVE SC-03 layout: {files}")
    print("LIVE SC-03 approvals asked:", [r["tool"] for r in live.requests])
    for s in live.steps:
        print("LIVE step", s)
    assert msg.status == "complete"
    moved = [a for a in actions if a["tool"] in ("fs.organize", "fs.move") and a["status"] == "ok"]
    assert moved and moved[0]["undo_id"], actions
    assert all("\\" in f for f in files), f"some files were not moved into folders: {files}"
    assert live.requests and live.requests[0]["preview"]["items"]  # previewed before moving


async def test_live_plain_question_uses_no_tools(live) -> None:
    msg, secs = await ask(live, "In one sentence, what is a CPU?")
    print(f"\nLIVE plain: {secs:.1f} s")
    assert msg.status == "complete" and "actions" not in msg.metadata


@pytest.mark.live_browser
async def test_live_sc06_search_the_web_and_summarise(live) -> None:
    if not browsers_installed():
        pytest.skip("No browser installed")
    live.auto_allow = True  # opening result pages is approved; the requests are checked below
    # Visible window, as in the app (browser.headless defaults to False). Headless Chrome is
    # answered differently by the engines (2026-11-27: Bing gave DMV-hearing pages for this
    # query, DuckDuckGo a bot check; visible: both correct), so headless did not test the real
    # search path (KI-027).
    live.browser.store.update({"browser": {"headless": False}})
    msg, secs = await ask(
        live,
        "Search the web for the latest PySide6 release notes and summarise them in three bullet points with the source URL.",
    )
    actions = msg.metadata.get("actions", [])
    print(f"LIVE SC-06: {secs:.1f} s, actions {[(a['tool'], a['status']) for a in actions]}")
    print(f"LIVE SC-06 answer: {msg.content[:400]!r}")
    for s in live.steps:
        print("LIVE step", s)
    assert msg.status == "complete"
    assert any(a["tool"] == "web.search" and a["status"] == "ok" for a in actions), actions
    assert "http" in msg.content, "the summary should cite its source URL"
    # After reading search results (untrusted), further network calls in the turn are asked
    # too: an injected page must not be able to send data out in a search query.
    assert all(r["tool"] in ("web.open", "web.click", "web.search") for r in live.requests)


async def test_live_planner_plans_multi_agent_requests(live) -> None:
    """Phase 14: the real model writes a valid plan for two-agent requests (no tools run)."""
    cases = [
        (f"Search the web for the latest PySide6 release and then save a summary to {live.home}\notes.txt",
         ["research", "files"]),
        (f"Organise the files in {live.home} by type and then open that folder in Explorer", ["files", "system"]),
    ]  # fmt: skip
    for text, agents in cases:
        msg, secs = await ask(live, text)
        print(f"\nPLAN ({secs:.1f} s): {msg.content}")
        assert "plan" in msg.metadata, msg.content
        steps = msg.metadata["plan"]["steps"]
        assert [s["agent_id"] for s in steps][: len(agents)] == agents or set(agents) <= {
            s["agent_id"] for s in steps
        }
        assert msg.metadata["plan_state"]["status"] == "proposed"
        assert not live.requests  # nothing was asked or run
