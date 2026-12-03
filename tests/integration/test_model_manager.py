"""ModelManager with a scripted provider, real DB, real TaskManager and real settings."""

from __future__ import annotations

import asyncio
from collections import namedtuple
from pathlib import Path

import pytest

from jarvis.brain.catalog import load_catalog
from jarvis.brain.model_manager import ModelManager
from jarvis.brain.providers.fake import FakeProvider
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import ChatMessage, LoadedModel, ProviderHealth
from jarvis.contracts.tasks import TaskState
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.data.repos.models import ModelRepository
from jarvis.tasks.manager import TaskManager

pytestmark = pytest.mark.integration
CATALOG = Path(__file__).resolve().parents[2] / "config" / "model_catalog.toml"


class StubRuntime:
    def __init__(self, status: str = "running") -> None:
        self.state = status
        self.started = 0
        self.stopped = 0

    async def status(self) -> ProviderHealth:
        return ProviderHealth(provider="ollama", status=self.state, version="0.40.16")

    async def start(self) -> ProviderHealth:
        self.started += 1
        self.state = "running"
        return await self.status()

    async def stop(self) -> None:
        self.stopped += 1

    def start_watchdog(self) -> None:
        pass


@pytest.fixture
async def mm(paths: AppPaths, db: Database, bus: EventBus, monkeypatch):
    # Tests control memory: never depend on how much RAM this machine has free right now.
    plenty = namedtuple("vm", "total available")(16 * 2**30, 12 * 2**30)
    monkeypatch.setattr("jarvis.brain.model_manager.psutil.virtual_memory", lambda: plenty)
    store = SettingsStore(paths.settings_file)
    store.load()
    tasks = TaskManager(bus, None)
    await tasks.start()
    fake = FakeProvider(
        models={
            "qwen3:4b": ["completion", "tools", "thinking"],
            "gemma3:4b": ["completion", "vision"],
        },
        token_delay=0.001,
    )
    caps = CapabilityRegistry(bus)
    runtime = StubRuntime()
    manager = ModelManager(
        fake,
        runtime,
        load_catalog(CATALOG),
        ModelRepository(db),
        tasks,
        store,
        caps,
        bus,
        paths.models,
    )
    manager.fake = fake  # type: ignore[attr-defined]
    manager.stub = runtime  # type: ignore[attr-defined]
    yield manager
    await tasks.shutdown()


async def test_capability_reflects_real_state(mm: ModelManager) -> None:
    mm.store.update(
        {"models": {"profiles_initialised": True}}
    )  # profiles stay as the user left them
    caps = mm.capabilities
    mm.stub.state = "not_installed"
    await mm.refresh()
    assert caps.get("llm").status is CapabilityStatus.NOT_INSTALLED
    mm.stub.state = "stopped"
    await mm.refresh()
    assert caps.get("llm").status is CapabilityStatus.ERROR
    mm.stub.state = "running"
    state = await mm.refresh()
    assert caps.get("llm").status is CapabilityStatus.NOT_INSTALLED  # no balanced model chosen
    assert "Balanced" in caps.get("llm").detail
    await mm.set_profile("balanced", "qwen3:4b")
    assert caps.get("llm").status is CapabilityStatus.AVAILABLE
    assert "qwen3:4b" in caps.get("llm").detail
    view = next(m for m in state.models if m.tag == "qwen3:4b")
    assert view.installed and view.in_catalog and view.fit == "good"
    assert any(m.tag == "qwen3:8b" and not m.installed for m in state.models)


async def test_first_run_assigns_installed_models_to_empty_profiles(mm: ModelManager) -> None:
    """Fresh install, models already in Ollama: chat works without picking each profile."""
    mm.store.update({"models": {"profiles": {"fast": "qwen3:4b"}}})  # the user's own choice
    await mm.refresh()
    profiles = mm.store.current.models.profiles
    assert profiles.balanced == "qwen3:4b" and profiles.vision == "gemma3:4b"
    assert profiles.fast == "qwen3:4b"  # kept, not replaced
    assert profiles.quality == "" and mm.store.current.models.profiles_initialised
    assert mm.capabilities.get("llm").status is CapabilityStatus.AVAILABLE


async def test_profile_set_to_none_later_stays_none(mm: ModelManager) -> None:
    await mm.refresh()
    assert mm.store.current.models.profiles.vision == "gemma3:4b"
    mm.store.update({"models": {"profiles": {"vision": ""}}})
    await mm.refresh()
    assert mm.store.current.models.profiles.vision == ""


async def test_no_assignment_while_the_engine_is_down(mm: ModelManager) -> None:
    mm.stub.state = "stopped"
    await mm.refresh()
    assert not mm.store.current.models.profiles_initialised
    assert mm.store.current.models.profiles.balanced == ""


async def test_profile_validation(mm: ModelManager) -> None:
    with pytest.raises(JarvisError) as err:
        await mm.set_profile("vision", "qwen3:4b")  # no vision capability
    assert err.value.code is ErrorCode.VALIDATION
    with pytest.raises(JarvisError) as err:
        await mm.set_profile("balanced", "missing:1b")
    assert err.value.code is ErrorCode.NOT_FOUND
    await mm.set_profile("vision", "gemma3:4b")
    assert mm.store.current.models.profiles.vision == "gemma3:4b"
    with pytest.raises(JarvisError) as err:
        mm.model_for("quality")
    assert err.value.code is ErrorCode.UNAVAILABLE


async def test_request_options_and_think_flag(mm: ModelManager) -> None:
    await mm.set_profile("balanced", "qwen3:4b")
    await mm.set_profile("vision", "gemma3:4b")
    r1 = await mm.build_request("balanced", [ChatMessage(role="user", content="hi")])
    assert r1.model == "qwen3:4b" and r1.think is False  # thinking model: reasoning off
    assert r1.options.num_thread == 4 and r1.options.num_ctx == 4096 and r1.keep_alive == "10m"
    r2 = await mm.build_request("vision", [ChatMessage(role="user", content="hi")])
    assert r2.think is None  # never send the flag to models that don't support it
    resp = await mm.chat("balanced", [ChatMessage(role="user", content="hello there")])
    assert resp.message.content


@pytest.mark.parametrize("avail_gb,unloaded", [(12, False), (4, True)])
async def test_other_models_unloaded_only_when_memory_is_short(
    mm: ModelManager, monkeypatch, avail_gb: int, unloaded: bool
) -> None:
    """ADR-024: keep the other model loaded when there is room (no reload thrash between an
    answer and its title job); unload it when loading would leave < KEEP_FREE_MB free."""
    vm = namedtuple("vm", "total available")(16 * 2**30, avail_gb * 2**30)
    monkeypatch.setattr("jarvis.brain.model_manager.psutil.virtual_memory", lambda: vm)
    await mm.set_profile("balanced", "qwen3:4b")
    fake = mm.fake
    fake.loaded_models = ["gemma3:4b"]

    async def loaded():
        return [LoadedModel(name=n, size_bytes=3_000_000_000) for n in fake.loaded_models]

    fake.loaded = loaded
    await mm.ensure_ready("balanced")
    assert ("gemma3:4b" not in fake.loaded_models) is unloaded


@pytest.mark.parametrize("released", [True, False])
async def test_waits_for_unloaded_memory_before_refusing(
    mm: ModelManager, monkeypatch, released: bool
) -> None:
    """Soak 2026-11-26: Ollama frees an unloaded model's RAM a moment after answering, so the
    guard must re-check for a while instead of refusing on the first reading."""
    await mm.set_profile("balanced", "qwen3:4b")
    monkeypatch.setattr(ModelManager, "UNLOAD_SETTLE_S", 0.3)
    monkeypatch.setattr(ModelManager, "UNLOAD_POLL_S", 0.01)
    vm = namedtuple("vm", "total available")
    state = {"avail_gb": 1}
    monkeypatch.setattr(
        "jarvis.brain.model_manager.psutil.virtual_memory",
        lambda: vm(16 * 2**30, state["avail_gb"] * 2**30),
    )
    fake = mm.fake
    fake.loaded_models = ["gemma3:4b"]

    async def loaded():
        return [LoadedModel(name=n, size_bytes=3_000_000_000) for n in fake.loaded_models]

    real_unload = fake.unload

    async def unload(name: str) -> None:
        await real_unload(name)
        if released:  # memory comes back only after a short delay, as with Ollama
            asyncio.get_running_loop().call_later(0.05, state.update, {"avail_gb": 8})

    fake.loaded = loaded
    fake.unload = unload
    if released:
        assert await mm.ensure_ready("balanced") == "qwen3:4b"
    else:
        with pytest.raises(JarvisError) as err:
            await mm.ensure_ready("balanced")
        assert err.value.code is ErrorCode.RESOURCE_LIMIT
    assert "gemma3:4b" not in fake.loaded_models


async def test_memory_guard(mm: ModelManager, monkeypatch) -> None:
    await mm.set_profile("balanced", "qwen3:4b")
    vm = namedtuple("vm", "total available")(16 * 2**30, 1 * 2**30)
    monkeypatch.setattr("jarvis.brain.model_manager.psutil.virtual_memory", lambda: vm)
    with pytest.raises(JarvisError) as err:
        await mm.ensure_ready("balanced")
    assert err.value.code is ErrorCode.RESOURCE_LIMIT and "MB available" in err.value.info.message


async def test_download_progress_install_and_auto_assign(mm: ModelManager) -> None:
    events: list[float] = []
    mm.bus.subscribe(
        "task.updated",
        lambda e: (
            events.append(e.payload.get("progress"))
            if e.payload.get("kind") == "model.download"
            else None
        ),
    )
    handle = await mm.download("qwen3:1.7b")
    snap = await handle.wait()
    assert snap.status is TaskState.SUCCEEDED, snap.error
    assert snap.result == {"model": "qwen3:1.7b", "assigned_profile": "fast"}
    assert mm.store.current.models.profiles.fast == "qwen3:1.7b"
    stored = await mm.repo.all()
    assert stored["qwen3:1.7b"]["license"] == "Apache-2.0"
    assert any(p is not None and p > 0 for p in events)


async def test_downloads_run_one_at_a_time(mm: ModelManager) -> None:
    order: list[str] = []
    original = mm.fake.pull

    async def slow_pull(model: str):
        order.append(f"start {model}")
        async for p in original(model):
            await asyncio.sleep(0.02)
            yield p
        order.append(f"end {model}")

    mm.fake.pull = slow_pull
    h1 = await mm.download("qwen3:1.7b")
    h2 = await mm.download("gemma3:1b")
    await asyncio.gather(h1.wait(), h2.wait())
    assert order == ["start qwen3:1.7b", "end qwen3:1.7b", "start gemma3:1b", "end gemma3:1b"]


async def test_download_cancel(mm: ModelManager) -> None:
    async def endless(model: str):
        from jarvis.contracts.llm import PullProgress

        i = 0
        while True:
            i += 1
            yield PullProgress(status="downloading", completed=i, total=10_000)
            await asyncio.sleep(0.01)

    mm.fake.pull = endless
    handle = await mm.download("qwen3:1.7b")
    await asyncio.sleep(0.1)
    snap = await handle.cancel()
    assert snap.status is TaskState.CANCELLED
    assert mm._downloading is None


async def test_download_validation(mm: ModelManager, monkeypatch) -> None:
    with pytest.raises(JarvisError) as err:
        await mm.download("random/model:latest")
    assert err.value.code is ErrorCode.VALIDATION
    du = namedtuple("du", "total used free")(100, 99, 10_000_000)
    monkeypatch.setattr("jarvis.brain.model_manager.shutil.disk_usage", lambda _p: du)
    with pytest.raises(JarvisError) as err:
        await mm.download("qwen3:8b")
    assert err.value.code is ErrorCode.RESOURCE_LIMIT
    mm.stub.state = "stopped"
    with pytest.raises(JarvisError) as err:
        await mm.download("qwen3:1.7b")
    assert err.value.code is ErrorCode.UNAVAILABLE


async def test_delete_clears_profiles(mm: ModelManager) -> None:
    await mm.set_profile("balanced", "qwen3:4b")
    state = await mm.delete("qwen3:4b")
    assert mm.store.current.models.profiles.balanced == ""
    assert not next(m for m in state.models if m.tag == "qwen3:4b").installed
    assert mm.capabilities.get("llm").status is CapabilityStatus.NOT_INSTALLED


async def test_benchmark_records_results(mm: ModelManager) -> None:
    mm.fake.replies = [
        "OK",
        "A CPU executes instructions.",
        "- a\n- b\n- c",
        '{"intent": "open app", "needs_tools": true}',
    ]
    handle = await mm.benchmark("qwen3:4b")
    snap = await handle.wait()
    assert snap.status is TaskState.SUCCEEDED, snap.error
    assert snap.resource_class == "llm"
    stored = (await mm.repo.all())["qwen3:4b"]["benchmark"]
    assert stored.tokens_per_second > 0 and stored.cases["json"]["valid"] is True
    state = await mm.refresh()
    assert next(m for m in state.models if m.tag == "qwen3:4b").benchmark is not None


async def test_start_engine_when_stopped(mm: ModelManager) -> None:
    mm.stub.state = "stopped"
    state = await mm.start_engine()
    assert mm.stub.started == 1 and state.health.status == "running"
    await mm.close()
    assert mm.stub.stopped == 1
