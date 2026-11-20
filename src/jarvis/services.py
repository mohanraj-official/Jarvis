"""Service container: builds and tears down core services on the core loop.

This is the composition root for non-UI services. Later phases add their services here
(model manager, conversation service, tool executor, ...).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.agents.orchestrator import Orchestrator
from jarvis.agents.registry import AgentRegistry, load_agents
from jarvis.agents.router import GROUPS
from jarvis.agents.single_loop import ToolLoop
from jarvis.brain.catalog import load_catalog
from jarvis.brain.model_manager import ModelManager
from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.chat.service import ConversationService
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.config import Settings, SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.externals import ExternalsRegistry
from jarvis.core.paths import AppPaths
from jarvis.core.procs import ProcessSupervisor
from jarvis.data import migrate
from jarvis.data.db import Database
from jarvis.data.repos.conversations import ConversationRepository
from jarvis.data.repos.documents import DocumentRepository
from jarvis.data.repos.models import ModelRepository
from jarvis.data.repos.tasks import TaskRepository
from jarvis.dev.github import GitHub
from jarvis.dev.service import DevWorkspaceService
from jarvis.integrations.browser import BrowserService, browsers_installed
from jarvis.integrations.comfyui import ComfyUI
from jarvis.integrations.ffmpeg import FFmpeg
from jarvis.integrations.ollama_runtime import OllamaRuntime
from jarvis.media.bg_removal import BackgroundRemover
from jarvis.media.service import MediaService
from jarvis.memory.indexer import DocumentIndexer
from jarvis.memory.service import MemoryService
from jarvis.security.elevation.client import ElevationClient, is_elevated
from jarvis.security.emergency_stop import EmergencyStop
from jarvis.security.service import SecurityService
from jarvis.security.web_policy import WebPolicy
from jarvis.tasks.manager import TaskManager
from jarvis.tasks.policy import PolicySettings, ResourcePolicy
from jarvis.tasks.retention import RetentionScheduler
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.builtin.cmd_templates import load_templates
from jarvis.tools.builtin.dev import dev_tools
from jarvis.tools.builtin.image import image_tools
from jarvis.tools.builtin.media import media_tools
from jarvis.tools.builtin.memory import memory_tools
from jarvis.tools.builtin.vision import vision_tools
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.executor import RESUMABLE_TOOLS, ToolExecutor
from jarvis.tools.limits import Limits
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.undo import UndoStore
from jarvis.vision.service import VisionService
from jarvis.voice.assets import VoiceAssets, load_manifest
from jarvis.voice.stt_client import STTClient
from jarvis.voice.voice_service import VoiceService

log = logging.getLogger(__name__)
IMAGE_GROUPS = {"bg_removal": "Background removal (ISNet, 179 MB)"}


@dataclass
class Services:
    paths: AppPaths
    settings: Settings
    bus: EventBus
    db: Database
    procs: ProcessSupervisor
    externals: ExternalsRegistry
    capabilities: CapabilityRegistry
    tasks: TaskManager
    models: ModelManager
    chat: ConversationService
    security: SecurityService
    tools: ToolRegistry
    executor: ToolExecutor
    elevation: ElevationClient
    browser: BrowserService
    memory: MemoryService
    voice: VoiceService
    vision: VisionService
    dev: DevWorkspaceService
    image_assets: VoiceAssets
    migration: migrate.MigrationReport
    interrupted_tasks: list[str]
    media: MediaService | None = None
    agents: Orchestrator | None = None
    retention: RetentionScheduler | None = None
    stop: EmergencyStop | None = None
    resumable_tasks: list[str] = field(default_factory=list)  # interrupted, can be resumed
    requeued_tasks: list[str] = field(default_factory=list)  # waiting at exit, queued again

    async def close(self) -> None:
        """Ordered, time-bounded shutdown: tasks → child processes → database.

        Each step has its own budget so the whole sequence finishes well inside the runtime's
        shutdown-hook timeout, and the database is always closed (shielded from cancellation).
        """
        self.chat.close()
        try:
            await asyncio.wait_for(self.voice.close(), 5.0)  # microphone closed first
        except Exception:
            log.exception("voice did not close cleanly")
        await self.security.close()  # deny anything still waiting for approval
        self.elevation.close()  # remove the session key folder
        try:
            await asyncio.wait_for(self.browser.close(), 12.0)
        except Exception:
            log.exception("browser did not close cleanly")
        grace = min(self.settings.runtime.shutdown_timeout_s, 3.0)
        if self.retention is not None:
            await self.retention.stop()
        try:
            await asyncio.wait_for(self.tasks.shutdown(grace=grace), grace + 2.0)
        except Exception:
            log.exception("task shutdown did not complete cleanly")
        try:
            await asyncio.wait_for(self.models.close(), 3.0)  # stops a JARVIS-managed Ollama only
        except Exception:
            log.exception("model engine shutdown did not complete cleanly")
        try:
            await asyncio.wait_for(self.procs.shutdown(), 3.0)
        except Exception:
            log.exception("process shutdown did not complete cleanly")
        await asyncio.shield(self.db.close())


async def build_services(
    paths: AppPaths,
    settings: Settings,
    bus: EventBus,
    store: SettingsStore | None = None,
    *,
    start_engine: bool = True,
) -> Services:
    """Must run on the core loop."""
    report = await asyncio.to_thread(migrate.migrate, paths.database_file, paths.backups)
    if report.applied:
        log.info(
            "database migrated",
            extra={"from": report.previous_version, "to": report.current_version},
        )
    db = Database(paths.database_file)
    await db.open()
    procs = ProcessSupervisor()
    externals = ExternalsRegistry(procs, overrides=settings.externals.model_dump())
    capabilities = CapabilityRegistry(bus)

    def policy_settings() -> PolicySettings:
        s = store.current.tasks if store is not None else settings.tasks
        return PolicySettings(
            s.policy_enabled, s.battery_min_percent, s.ram_min_gb, s.heavy_pair_min_gb
        )

    tasks = TaskManager(
        bus,
        TaskRepository(db),
        slots=settings.tasks.slots(),
        cancel_grace_s=settings.tasks.cancel_grace_s,
        policy=ResourcePolicy(policy_settings),
    )
    interrupted = await tasks.start()
    if store is None:  # headless callers without a settings file on hand
        store = SettingsStore(paths.settings_file)
        await asyncio.to_thread(store.load)
    provider = OllamaProvider(settings.models.provider_url)
    runtime = OllamaRuntime(provider, procs, externals, settings.models, paths.models)
    catalog = await asyncio.to_thread(load_catalog, paths.config / "model_catalog.toml")
    models = ModelManager(
        provider,
        runtime,
        catalog,
        ModelRepository(db),
        tasks,
        store,
        capabilities,
        bus,
        paths.models,
    )
    chat = ConversationService(ConversationRepository(db), models, tasks, bus, store, capabilities)
    await chat.start()
    security = SecurityService(db, bus, paths)
    await security.start()
    limits = Limits.from_settings(settings.security)
    undo = UndoStore(db)
    elevation = ElevationClient(paths.temp)
    templates, template_error = await asyncio.to_thread(
        load_templates, paths.config / "command_templates.toml"
    )
    if template_error:
        log.error("command templates invalid, none available: %s", template_error)
    registry = ToolRegistry(
        builtin_tools(
            limits,
            security.guard.is_sensitive,
            undo=undo,
            guard=security.guard,
            procs=procs,
            externals=externals,
            templates=templates,
            elevation=elevation,
        )
    )
    browser = BrowserService(
        paths.data / "browser_profile", store, WebPolicy.load(paths.config / "web_policy.toml"), bus
    )
    for tool in web_tools(
        browser, paths.data / "screenshots", Path.home() / "Downloads" / "JARVIS"
    ):
        registry.register(tool)
    indexer = DocumentIndexer(DocumentRepository(db), tasks, bus, security.guard)
    await indexer.start()
    memory = MemoryService(db, bus, store, indexer)
    for tool in memory_tools(memory):
        registry.register(tool)
    chat.memory = memory
    capabilities.set(
        "memory",
        CapabilityStatus.AVAILABLE,
        "Saved memories (yours to view, edit and delete on the Memory page), keyword search "
        "over memories, chats and indexed documents.",
    )
    manifest = await asyncio.to_thread(load_manifest, paths.config / "voice_assets.toml")
    voice = VoiceService(
        procs, bus, store, VoiceAssets(manifest, paths.models / "voice"), capabilities,
        paths.data / "voice_debug",
    )  # fmt: skip
    await voice.start()
    vision = VisionService(models, bus, store, capabilities, paths.temp / "captures")
    await vision.start()
    for tool in vision_tools(vision):
        registry.register(tool)
    chat.vision = vision
    import sys as _sys

    dev = DevWorkspaceService(
        security, procs, bus, store, models, templates, paths.data, paths.backups,
        own_roots=[paths.root, Path(_sys.prefix)], github=GitHub(security.secrets),
    )  # fmt: skip
    for tool in dev_tools(dev):
        registry.register(tool)
    image_manifest = await asyncio.to_thread(
        load_manifest, paths.config / "image_assets.toml", IMAGE_GROUPS
    )
    image_assets = VoiceAssets(image_manifest, paths.models / "image", IMAGE_GROUPS)
    remover = BackgroundRemover(paths.models / "image" / "bg" / "isnet-general-use.onnx")
    for tool in image_tools(remover, ComfyUI(), security.guard):
        registry.register(tool)
    capabilities.set(
        "image",
        CapabilityStatus.AVAILABLE if remover.available else CapabilityStatus.EXPERIMENTAL,
        "Convert, resize, rotate, crop, compress, strip metadata, enhance, classic 2× enlarge"
        + (
            ", remove backgrounds"
            if remover.available
            else "; background removal model not downloaded"
        )
        + ". Generating images only through a ComfyUI you run yourself.",
    )
    media = MediaService(
        FFmpeg(externals, procs),
        voice,
        models,
        capabilities,
        paths.data / "media",
        # a worker of its own, so live voice keeps working during long transcriptions
        lambda: STTClient(procs, threads=voice.settings.stt_threads, timeout_s=300.0),
    )
    await media.start()
    for tool in media_tools(media, security.guard):
        registry.register(tool)
    capabilities.set(
        "dev_agent",
        CapabilityStatus.AVAILABLE,
        "Code workspaces: read and search code, reviewed patches with backups, project "
        "templates, tests and lint through approved commands, git (push asked every time).",
    )
    have_browser = browsers_installed()
    capabilities.set(
        "browser",
        CapabilityStatus.AVAILABLE if have_browser else CapabilityStatus.NOT_INSTALLED,
        "JARVIS browser window (installed Chrome, Edge as fallback)"
        if have_browser
        else "Neither Chrome nor Edge was found.",
    )
    executor = ToolExecutor(
        registry, security.permissions, security.guard, security.approvals, security.audit,
        security.calls, security.grant_repo, tasks, bus, capabilities, limits,
        running_elevated=is_elevated(),
    )  # fmt: skip
    capabilities.set(
        "tools",
        CapabilityStatus.EXPERIMENTAL if security.loaded.safe_mode else CapabilityStatus.AVAILABLE,
        security.loaded.error or f"{len(registry)} tools, all through the permission engine.",
    )
    chat.tools = ToolLoop(executor, registry, security)
    orchestrator = build_orchestrator(
        paths, registry, chat, models, tasks, bus, security, capabilities, store
    )
    chat.orchestrator = orchestrator
    dev.executor = executor
    # Phase 16: emergency stop (FR-SEC-012); the task manager and the executor refuse new work
    stop = EmergencyStop(
        tasks=tasks, procs=procs, security=security, bus=bus, browser=browser, voice=voice
    )
    tasks.gate = stop.reason
    executor.stop = stop
    # Phase 15: tasks that can be rebuilt after a restart, then re-queue what was still waiting
    tasks.register_resumer("memory.index", indexer.resumer)
    tasks.register_resumer("model.download", models.download_resumer)
    for name in RESUMABLE_TOOLS:
        tasks.register_resumer(f"tool.{name}", executor.resumer)
    requeued = await tasks.recover()
    resumable = []
    for task_id in interrupted:
        snap = await tasks.repo.get(task_id) if task_id not in requeued else None
        if snap is not None and tasks.can_resume(snap):
            resumable.append(task_id)
    retention = RetentionScheduler(tasks, lambda: store.current.tasks.retention_days)
    retention.start()
    loop = asyncio.get_running_loop()
    store.subscribe(lambda _s, changed: loop.call_soon_threadsafe(tasks.wake)
                    if any(k.startswith("tasks.") for k in changed) else None)  # fmt: skip
    capabilities.set(
        "system_agent",
        CapabilityStatus.EXPERIMENTAL if security.loaded.safe_mode else CapabilityStatus.AVAILABLE,
        "The assistant can use tools in chat (files, apps, processes, commands, windows, "
        "installs), each through the permission engine.",
    )
    if start_engine:
        await models.start()
    return Services(
        paths=paths,
        settings=settings,
        bus=bus,
        db=db,
        procs=procs,
        externals=externals,
        capabilities=capabilities,
        tasks=tasks,
        models=models,
        chat=chat,
        security=security,
        tools=registry,
        executor=executor,
        elevation=elevation,
        browser=browser,
        memory=memory,
        voice=voice,
        vision=vision,
        dev=dev,
        image_assets=image_assets,
        media=media,
        agents=orchestrator,
        retention=retention,
        stop=stop,
        resumable_tasks=resumable,
        requeued_tasks=requeued,
        migration=report,
        interrupted_tasks=interrupted,
    )


def build_orchestrator(
    paths,
    registry,
    chat,
    models,
    tasks,
    bus,
    security,
    capabilities,
    store,
    known_tools: set[str] | None = None,
) -> Orchestrator:
    """Agents from config/agents.toml (Phase 14). An invalid file stops start-up: a typo would
    otherwise silently change what an agent may do."""
    specs = registry.specs()
    names = known_tools if known_tools is not None else {s.name for s in specs}
    agent_specs = load_agents(paths.config / "agents.toml", names, set(GROUPS))

    def capability_usable(cap_id: str) -> tuple[bool, str]:
        cap = capabilities.get(cap_id)
        return (cap is not None and cap.usable, cap.detail if cap else f"{cap_id} is not set up")

    def policy_allows(name: str) -> bool:
        rule = security.loaded.rule_for(name)
        return rule is not None and rule[1].default != "deny"

    agents = AgentRegistry(
        agent_specs, tool_levels={s.name: s.level for s in specs if s.llm_visible},
        tool_capability={s.name: s.capability for s in specs}, policy_allows=policy_allows,
        capability_usable=capability_usable,
    )  # fmt: skip
    orchestrator = Orchestrator(agents, chat.tools, models, tasks, bus, security, chat.repo, store)
    enabled = [a.spec.name for a in agents.all_status() if a.enabled and a.spec.id != "main"]
    capabilities.set(
        "agents",
        CapabilityStatus.AVAILABLE,
        f"{len(enabled)} specialist agents ({', '.join(enabled)}); multi-step requests are planned "
        "and shown before anything runs.",
    )
    return orchestrator
