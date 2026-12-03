"""ModelManager (docs/09 M03): runtime status, catalog, profiles, downloads, resource guard,
benchmarks and the request helpers every later phase uses to talk to a model.

Truthful status (FR-UI-008 / no fake functionality): the ``llm`` capability is only
``available`` when the server answers *and* the Balanced profile's model is installed.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import psutil
from pydantic import BaseModel, Field

from jarvis.brain.catalog import Catalog, Fit, hardware_fit
from jarvis.brain.providers.base import LLMProvider, M
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.llm import (
    PROFILES,
    BenchmarkResult,
    ChatChunk,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    GenerationOptions,
    ModelInfo,
    ProfileName,
    ProviderHealth,
)
from jarvis.contracts.tasks import TaskSpec
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.clock import utc_now
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.data.repos.models import ModelRepository
from jarvis.integrations.ollama_runtime import OllamaRuntime, managed_models_dir
from jarvis.tasks.context import TaskContext
from jarvis.tasks.manager import TaskHandle, TaskManager

log = logging.getLogger(__name__)

PROFILE_CAPABILITY = {
    "fast": "completion",
    "balanced": "completion",
    "quality": "completion",
    "vision": "vision",
    "embedding": "embedding",
}
DISK_HEADROOM = 1.2
SMALL_MODEL_BYTES = 800_000_000  # embedding-size models may stay loaded next to a chat model
KEEP_FREE_MB = 1500  # leave at least this much RAM for Windows and the user's apps

BENCH_SUMMARY_TEXT = (
    "Local language models run entirely on the user's own computer. They trade some quality "
    "for privacy, zero running cost and offline availability. On laptops without a dedicated "
    "graphics card, inference runs on the processor, so smaller quantised models are used. "
    "Quantisation stores weights with fewer bits, which reduces memory use and speeds up "
    "generation at a small cost in accuracy. The time to the first token depends on how long "
    "the prompt is and whether the model is already loaded into memory. Generation speed is "
    "measured in tokens per second and depends mostly on memory bandwidth and the number of "
    "fast processor cores. Keeping one model loaded avoids repeated loading delays, but uses "
    "memory that other applications might need, so idle models are unloaded after a while."
)


class _BenchDecision(BaseModel):
    intent: str = Field(description="what the user wants, in a few words")
    needs_tools: bool


class ModelView(BaseModel):
    tag: str
    title: str
    profile: str | None = None
    params: str | None = None
    size_bytes: int = 0
    ram_mb: int | None = None
    license: str | None = None
    license_kind: str | None = None
    notes: str = ""
    recommended: bool = False
    in_catalog: bool = False
    fit: Fit | None = None
    installed: bool = False
    loaded: bool = False
    capabilities: list[str] = Field(default_factory=list)
    assigned_profiles: list[str] = Field(default_factory=list)
    benchmark: BenchmarkResult | None = None


class EngineState(BaseModel):
    health: ProviderHealth
    models: list[ModelView]
    profiles: dict[str, str]
    models_dir: str | None  # None when an external server (Ollama app) decides the folder
    total_ram_mb: int
    available_ram_mb: int
    downloading: str | None = None


class ModelManager:
    UNLOAD_SETTLE_S = 5.0  # how long to wait for an unloaded model's memory to come back
    UNLOAD_POLL_S = 0.25

    def __init__(
        self,
        provider: LLMProvider,
        runtime: OllamaRuntime,
        catalog: Catalog,
        repo: ModelRepository,
        tasks: TaskManager,
        settings_store: SettingsStore,
        capabilities: CapabilityRegistry,
        bus: EventBus,
        default_models_dir: Path,
    ) -> None:
        self.provider = provider
        self.runtime = runtime
        self.catalog = catalog
        self.repo = repo
        self.tasks = tasks
        self.store = settings_store
        self.capabilities = capabilities
        self.bus = bus
        self.default_models_dir = default_models_dir
        self._download_lock = asyncio.Lock()
        self._downloading: str | None = None
        self._show_cache: dict[str, ModelInfo] = {}
        self._last_state: EngineState | None = None

    @property
    def settings(self):
        return self.store.current.models

    # -- lifecycle -------------------------------------------------------------------------
    async def start(self) -> None:
        """Probe (and if allowed, start) the engine in the background; never blocks startup."""
        self._bg = asyncio.create_task(self._startup(), name="model-manager-start")

    async def _startup(self) -> None:
        try:
            health = await self.runtime.status()
            if health.status == "stopped" and self.settings.manage_ollama:
                with contextlib.suppress(JarvisError):
                    await self.runtime.start()
            self.runtime.start_watchdog()
        finally:
            with contextlib.suppress(Exception):
                await self.refresh()

    async def close(self) -> None:
        bg = getattr(self, "_bg", None)
        if bg is not None and not bg.done():
            bg.cancel()
        await self.runtime.stop()
        aclose = getattr(self.provider, "aclose", None)
        if aclose is not None:
            await aclose()

    async def start_engine(self) -> EngineState:
        await self.runtime.start()
        return await self.refresh()

    # -- state -----------------------------------------------------------------------------
    def models_dir(self) -> Path:
        return managed_models_dir(self.settings, self.default_models_dir)

    async def refresh(self) -> EngineState:
        health = await self.runtime.status()
        installed: dict[str, ModelInfo] = {}
        loaded: set[str] = set()
        if health.status == "running":
            for m in await self.provider.list_models():
                installed[m.name] = m
            loaded = {m.name for m in await self.provider.loaded()}
            for name in installed:
                if name not in self._show_cache:
                    with contextlib.suppress(JarvisError):
                        self._show_cache[name] = await self.provider.show(name)
        if installed and not self.settings.profiles_initialised:
            await self._assign_installed_models(installed)
        stored = await self.repo.all()
        profiles = self.settings.profiles.model_dump()
        vm = psutil.virtual_memory()
        total_mb = vm.total // 2**20
        views: dict[str, ModelView] = {}
        for entry in self.catalog.models:
            views[entry.tag] = ModelView(
                tag=entry.tag, title=entry.title, profile=entry.profile, params=entry.params,
                size_bytes=entry.size_bytes, ram_mb=entry.ram_mb, license=entry.license,
                license_kind=entry.license_kind, notes=entry.notes, recommended=entry.recommended,
                in_catalog=True, fit=hardware_fit(entry.ram_mb, total_mb),
                capabilities=list(entry.capabilities),
            )  # fmt: skip
        for name, info in installed.items():
            view = views.get(name) or ModelView(tag=name, title=name, size_bytes=info.size_bytes)
            view.installed = True
            view.size_bytes = info.size_bytes or view.size_bytes
            if name in self._show_cache and self._show_cache[name].capabilities:
                view.capabilities = self._show_cache[name].capabilities
            views[name] = view
        for name, view in views.items():
            view.loaded = name in loaded
            view.assigned_profiles = [p for p, tag in profiles.items() if tag == name]
            if name in stored:
                view.benchmark = stored[name]["benchmark"]
        state = EngineState(
            health=health,
            models=list(views.values()),
            profiles=profiles,
            models_dir=str(self.models_dir())
            if health.status != "running" or health.managed
            else None,
            total_ram_mb=total_mb,
            available_ram_mb=vm.available // 2**20,
            downloading=self._downloading,
        )
        self._last_state = state
        self._update_capability(state, installed)
        self.bus.publish("model.status", state)
        return state

    async def _assign_installed_models(self, installed: dict[str, ModelInfo]) -> None:
        """First run: fill each empty profile with an installed catalog model meant for it
        (recommended first, then catalog order), so models already in Ollama work at once.

        Runs once (``profiles_initialised``); never replaces a profile the user has set.
        Found 2026-11-27: a fresh install with three models in Ollama showed "AI engine:
        setup needed" until each profile was picked by hand.
        """
        current = self.settings.profiles.model_dump()
        picks: dict[str, str] = {}
        for entry in sorted(self.catalog.models, key=lambda e: not e.recommended):
            if entry.tag in installed and not current.get(entry.profile):
                picks.setdefault(entry.profile, entry.tag)
        update: dict[str, Any] = {"profiles_initialised": True}
        if picks:
            update["profiles"] = picks
            log.info("assigned installed models to empty profiles: %s", picks)
        await asyncio.to_thread(self.store.update, {"models": update})

    def _update_capability(self, state: EngineState, installed: dict[str, ModelInfo]) -> None:
        h = state.health
        balanced = state.profiles.get("balanced") or ""
        if h.status == "not_installed":
            self.capabilities.set("llm", CapabilityStatus.NOT_INSTALLED, "Ollama is not installed.")
        elif h.status in ("stopped", "error"):
            self.capabilities.set(
                "llm", CapabilityStatus.ERROR, h.detail or "Ollama is not running."
            )
        elif h.status == "starting":
            self.capabilities.set("llm", CapabilityStatus.NOT_INSTALLED, "Starting Ollama…")
        elif not installed:
            self.capabilities.set(
                "llm",
                CapabilityStatus.NOT_INSTALLED,
                f"Ollama {h.version} running; no model downloaded yet.",
            )
        elif not balanced or balanced not in installed:
            self.capabilities.set(
                "llm",
                CapabilityStatus.NOT_INSTALLED,
                "Choose a model for the Balanced profile in Models.",
            )
        else:
            self.capabilities.set(
                "llm", CapabilityStatus.AVAILABLE, f"{balanced} via Ollama {h.version}"
            )

    # -- profiles --------------------------------------------------------------------------
    async def _capabilities_of(self, tag: str) -> list[str]:
        if tag not in self._show_cache:
            self._show_cache[tag] = await self.provider.show(tag)
        return self._show_cache[tag].capabilities

    async def set_profile(self, profile: ProfileName, tag: str) -> EngineState:
        if profile not in PROFILES:
            raise JarvisError.of(ErrorCode.VALIDATION, f"Unknown profile {profile}")
        if tag:
            caps = await self._capabilities_of(tag)  # raises NOT_FOUND if not installed
            needed = PROFILE_CAPABILITY[profile]
            if caps and needed not in caps:
                raise JarvisError.of(
                    ErrorCode.VALIDATION,
                    f"{tag} cannot be used for the {profile} profile (needs '{needed}').",
                )
        await asyncio.to_thread(self.store.update, {"models": {"profiles": {profile: tag}}})
        return await self.refresh()

    def model_for(self, profile: ProfileName) -> str:
        tag = getattr(self.settings.profiles, profile)
        if not tag:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE,
                f"No model is assigned to the {profile} profile.",
                hint="Open Models and download or assign one.",
            )
        return tag

    # -- resource guard ----------------------------------------------------------------------
    async def ensure_ready(self, profile: ProfileName) -> str:
        """Return the profile's model tag after a memory check (FR-BRN-009).

        Other loaded models are unloaded only when free memory would otherwise drop below
        ``KEEP_FREE_MB`` after loading this one. Unloading unconditionally made consecutive
        jobs on different profiles (e.g. answer → auto-title) reload models every time.
        """
        tag = self.model_for(profile)
        await self._capabilities_of(tag)  # NOT_FOUND if the model is not installed
        loaded = await self.provider.loaded()
        if any(m.name == tag for m in loaded):
            return tag
        entry = self.catalog.get(tag)
        need_mb = entry.ram_mb if entry else 0
        avail_mb = psutil.virtual_memory().available // 2**20
        if avail_mb - need_mb < KEEP_FREE_MB:
            unloaded = False
            for m in loaded:
                if m.size_bytes > SMALL_MODEL_BYTES:
                    log.info("unloading %s to make room for %s", m.name, tag)
                    await self.provider.unload(m.name)
                    unloaded = True
            if unloaded:
                avail_mb = await self._wait_for_released_memory(need_mb, avail_mb)
        if need_mb and avail_mb < need_mb * 0.8:
            raise JarvisError.of(
                ErrorCode.RESOURCE_LIMIT,
                f"Not enough free memory for {tag}: about {need_mb} MB needed, "
                f"{avail_mb} MB available.",
                hint="Close memory-heavy apps (browsers, IDEs) or use the Fast profile.",
            )
        return tag

    async def _wait_for_released_memory(self, need_mb: int, before_mb: int) -> int:
        """Poll free memory after an unload until the new model fits or ``UNLOAD_SETTLE_S``.

        Ollama answers the unload request before its runner process has exited, so reading
        free memory straight away still counts the old model (soak 2026-11-26: 66 of 123
        chats refused with ~2 GB "available" right after a 1.8 GB model was unloaded).
        """
        deadline = time.monotonic() + self.UNLOAD_SETTLE_S
        avail_mb = psutil.virtual_memory().available // 2**20
        while avail_mb < need_mb * 0.8 and time.monotonic() < deadline:
            await asyncio.sleep(self.UNLOAD_POLL_S)
            avail_mb = psutil.virtual_memory().available // 2**20
        log.info(
            "free memory after unload: %d MB -> %d MB (%s)",
            before_mb,
            avail_mb,
            "enough" if avail_mb >= need_mb * 0.8 else "still short",
        )
        return avail_mb

    def options(self, **overrides: Any) -> GenerationOptions:
        base = {"num_thread": self.settings.num_thread, "num_ctx": self.settings.num_ctx}
        base.update({k: v for k, v in overrides.items() if v is not None})
        return GenerationOptions(**base)

    async def supports_tools(self, profile: ProfileName) -> bool:
        """Whether the profile's model can call tools natively (Ollama capability "tools")."""
        try:
            return "tools" in await self._capabilities_of(self.model_for(profile))
        except JarvisError:
            return False

    async def build_request(
        self, profile: ProfileName, messages: list[ChatMessage], **kw: Any
    ) -> ChatRequest:
        tag = await self.ensure_ready(profile)
        caps = await self._capabilities_of(tag)
        opts = self.options(**kw.pop("options", {}))
        return ChatRequest(
            model=tag,
            messages=messages,
            options=opts,
            keep_alive=self.settings.keep_alive,
            think=False if "thinking" in caps else None,
            **kw,
        )

    async def stream(
        self, profile: ProfileName, messages: list[ChatMessage], **kw: Any
    ) -> AsyncIterator[ChatChunk]:
        req = await self.build_request(profile, messages, **kw)
        await self.repo.touch(req.model)
        async for chunk in self.provider.stream(req):
            yield chunk

    async def chat(
        self, profile: ProfileName, messages: list[ChatMessage], **kw: Any
    ) -> ChatResponse:
        req = await self.build_request(profile, messages, **kw)
        await self.repo.touch(req.model)
        return await self.provider.chat(req)

    async def structured(
        self, profile: ProfileName, messages: list[ChatMessage], schema: type[M], **kw: Any
    ) -> M:
        req = await self.build_request(profile, messages, **kw)
        return await self.provider.structured(req, schema)

    async def unload_all(self) -> None:
        for m in await self.provider.loaded():
            await self.provider.unload(m.name)

    # -- downloads -----------------------------------------------------------------------------
    def _check_disk(self, size_bytes: int) -> None:
        target = self.models_dir()
        probe = target if target.exists() else Path(target.anchor or ".")
        free = shutil.disk_usage(probe).free
        if free < size_bytes * DISK_HEADROOM:
            raise JarvisError.of(
                ErrorCode.RESOURCE_LIMIT,
                f"Not enough disk space in {target}: {free / 1e9:.1f} GB free, "
                f"{size_bytes * DISK_HEADROOM / 1e9:.1f} GB needed.",
            )

    async def download(self, tag: str) -> TaskHandle:
        """Queue a catalog model download (one at a time; resumable; FR-BRN-010)."""
        entry = self.catalog.get(tag)
        if entry is None:
            raise JarvisError.of(ErrorCode.VALIDATION, f"{tag} is not in the model catalog.")
        health = await self.runtime.status()
        if health.status != "running":
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, "Start the AI engine before downloading models."
            )
        await asyncio.to_thread(self._check_disk, entry.size_bytes)
        spec = TaskSpec(kind="model.download", title=f"Download {entry.title}", input={"tag": tag},
                        resumable=True, notify="always")  # fmt: skip
        return await self.tasks.submit(spec, self._download_fn(tag, entry))

    async def download_resumer(self, snap, checkpoint) -> Any:
        """Resume an interrupted download (Phase 15): Ollama continues partial pulls itself."""
        tag = (snap.input or {}).get("tag")
        entry = self.catalog.get(tag) if tag else None
        if entry is None or (await self.runtime.status()).status != "running":
            return None
        return self._download_fn(tag, entry)

    def _download_fn(self, tag: str, entry):
        async def run(ctx: TaskContext) -> dict[str, Any]:
            if self._download_lock.locked():
                ctx.progress(None, "Waiting for the current download to finish")
            async with self._download_lock:
                self._downloading = tag
                try:
                    await self.refresh()
                    async for p in self.provider.pull(tag):
                        frac = p.fraction
                        msg = p.status
                        if p.total:
                            msg = f"{p.completed / 1e9:.2f} of {p.total / 1e9:.2f} GB"
                        ctx.progress(frac, msg)
                    names = {m.name for m in await self.provider.list_models()}
                    if tag not in names:
                        raise JarvisError.of(
                            ErrorCode.EXTERNAL, f"{tag} did not appear after download."
                        )
                    await self.repo.upsert_installed(
                        tag, size_bytes=entry.size_bytes, ram_required_mb=entry.ram_mb,
                        license_=entry.license, profile=entry.profile, catalog_id=entry.tag,
                    )  # fmt: skip
                    assigned = None
                    if not getattr(self.settings.profiles, entry.profile):
                        await asyncio.to_thread(
                            self.store.update, {"models": {"profiles": {entry.profile: tag}}}
                        )
                        assigned = entry.profile
                    return {"model": tag, "assigned_profile": assigned}
                finally:
                    self._downloading = None
                    with contextlib.suppress(Exception):
                        await self.refresh()

        return run

    async def delete(self, tag: str) -> EngineState:
        with contextlib.suppress(JarvisError):
            await self.provider.unload(tag)
        await self.provider.delete(tag)
        await self.repo.delete(tag)
        self._show_cache.pop(tag, None)
        profiles = self.settings.profiles.model_dump()
        cleared = {p: "" for p, t in profiles.items() if t == tag}
        if cleared:
            await asyncio.to_thread(self.store.update, {"models": {"profiles": cleared}})
        return await self.refresh()

    # -- benchmark -------------------------------------------------------------------------------
    async def benchmark(self, tag: str) -> TaskHandle:
        async def run(ctx: TaskContext) -> dict[str, Any]:
            result = await self.run_benchmark(tag, ctx)
            return result.model_dump(mode="json")

        spec = TaskSpec(
            kind="model.benchmark",
            title=f"Benchmark {tag}",
            resource_class="llm",
            input={"tag": tag},
        )
        return await self.tasks.submit(spec, run)

    async def run_benchmark(self, tag: str, ctx: TaskContext | None = None) -> BenchmarkResult:
        def step(frac: float, msg: str) -> None:
            if ctx is not None:
                ctx.progress(frac, msg)

        caps = await self._capabilities_of(tag)
        think = False if "thinking" in caps else None
        opts = self.options()
        peak = {"mb": 0.0}
        stop = asyncio.Event()

        async def sample_rss() -> None:
            while not stop.is_set():
                mb = await asyncio.to_thread(_ollama_rss_mb)
                peak["mb"] = max(peak["mb"], mb)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), 0.5)

        step(0.05, "Unloading other models")
        await self.unload_all()
        # Wait until the unloaded model's memory is actually released, so the peak measured
        # below belongs to this model only.
        for _ in range(40):
            if not await self.provider.loaded():
                break
            await asyncio.sleep(0.25)
        await asyncio.sleep(0.5)
        sampler = asyncio.create_task(sample_rss())
        try:

            def req(prompt: str, n: int, fmt: dict | None = None) -> ChatRequest:
                return ChatRequest(
                    model=tag, messages=[ChatMessage(role="user", content=prompt)],
                    options=opts.model_copy(
                        update={"num_predict": n, "temperature": 0.0, "seed": 7}
                    ),
                    keep_alive="5m", think=think, format=fmt,
                )  # fmt: skip

            step(0.15, "Loading model (cold start)")
            t0 = time.perf_counter()
            cold = await self.provider.chat(req("Reply with the single word OK.", 4))
            cold_wall = (time.perf_counter() - t0) * 1000

            step(0.35, "Short answer")
            qa = await self.provider.chat(
                req("In one sentence, what does a computer's CPU do?", 64)
            )

            step(0.6, "Summary of a long paragraph")
            summ = await self.provider.chat(
                req(f"Summarise in three short bullet points:\n\n{BENCH_SUMMARY_TEXT}", 160)
            )

            step(0.85, "Structured JSON decision")
            t1 = time.perf_counter()
            ok_json = True
            try:
                decision = await self.provider.structured(
                    req("User says: 'please open Notepad'. Classify the request.", 80),
                    _BenchDecision,
                )
                json_detail = decision.model_dump()
            except JarvisError as exc:
                ok_json, json_detail = False, {"error": exc.info.message}
            json_ms = (time.perf_counter() - t1) * 1000
        finally:
            stop.set()
            await sampler

        def tps(r: ChatResponse) -> float:
            return round(r.usage.tokens_per_second, 2)

        prompt_tps = (
            summ.usage.prompt_tokens / (summ.usage.prompt_eval_ms / 1000)
            if summ.usage.prompt_eval_ms
            else 0.0
        )
        result = BenchmarkResult(
            model=tag,
            measured_at=utc_now(),
            load_ms=round(cold.usage.load_ms, 1),
            first_token_ms=round(qa.first_token_ms or 0.0, 1),
            tokens_per_second=round((tps(qa) + tps(summ)) / 2, 2),
            prompt_tokens_per_second=round(prompt_tps, 1),
            peak_rss_mb=round(peak["mb"], 1) or None,
            num_thread=opts.num_thread,
            device="cpu",
            cases={
                "cold_start_wall_ms": round(cold_wall),
                "qa": {
                    "tps": tps(qa),
                    "first_token_ms": round(qa.first_token_ms or 0),
                    "tokens": qa.usage.completion_tokens,
                    # "length" = hit the token limit: the model rambled/reasoned instead of
                    # answering in one sentence (how the qwen3:4b thinking variant was caught).
                    "done_reason": qa.done_reason,
                    "answer": qa.message.content[:300],
                },
                "summary": {
                    "tps": tps(summ),
                    "prompt_tokens": summ.usage.prompt_tokens,
                    "first_token_ms": round(summ.first_token_ms or 0),
                    "done_reason": summ.done_reason,
                    "answer": summ.message.content[:600],
                },
                "json": {"valid": ok_json, "ms": round(json_ms), "result": json_detail},
            },
        )  # fmt: skip
        await self.repo.upsert_installed(
            tag, size_bytes=None, ram_required_mb=None, license_=None, profile=None, catalog_id=None
        )
        await self.repo.set_benchmark(tag, result)
        step(1.0, "Done")
        with contextlib.suppress(Exception):
            await self.refresh()
        return result


def _ollama_rss_mb() -> float:
    """Resident memory of the Ollama server and everything it spawned (Ollama 0.40 runs
    models in a separate ``llama-server`` child). Excludes the Ollama tray app."""
    roots = []
    for p in psutil.process_iter():  # not p.info: psutil shares it between listings
        try:
            name = p.name().lower()
        except psutil.Error:
            continue
        if name in ("ollama.exe", "ollama"):
            roots.append(p)
    seen: set[int] = set()
    total = 0
    for root in roots:
        try:
            procs = [root, *root.children(recursive=True)]
        except psutil.Error:
            continue
        for proc in procs:
            if proc.pid in seen:
                continue
            seen.add(proc.pid)
            with contextlib.suppress(psutil.Error):
                total += proc.memory_info().rss
    return total / 2**20
