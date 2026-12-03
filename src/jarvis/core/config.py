"""Typed settings (FR-FND-004, ADR-018).

The pydantic models below are the single source of truth for setting keys and defaults.
User values are persisted in ``<data>/settings.toml``. Writes are atomic
(temp file + ``os.replace``). An unreadable or invalid file is moved aside to
``settings.toml.bak-<UTC>`` and defaults are used; the reason is kept in
``SettingsStore.load_warning`` and published as an ``app.state`` warning.
"""

from __future__ import annotations

import copy
import logging
import os
import threading
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import tomli_w
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from jarvis.core.clock import utc_now

log = logging.getLogger(__name__)

SETTINGS_VERSION = 1


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class GeneralSettings(_Section):
    close_to_tray: bool = True
    start_with_windows: bool = False


class UISettings(_Section):
    theme: Literal["dark", "light"] = "dark"
    hotkey_floating: str = "Ctrl+Alt+J"
    hotkey_emergency_stop: str = "Ctrl+Alt+Shift+J"
    sidebar_collapsed: bool = False
    floating_pinned: bool = True
    # Main window geometry (Qt saveGeometry, hex). UI state, not configuration.
    window_geometry: str = ""
    # Logs GUI-thread stalls > 150 ms (diagnostics; NFR-PERF-001).
    stall_watchdog: bool = False


class LoggingSettings(_Section):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # When True, message/tool *contents* may be logged at DEBUG level (NFR-PRV-001).
    log_content: bool = False


class RuntimeSettings(_Section):
    io_workers: int = Field(default=4, ge=1, le=16)
    shutdown_timeout_s: float = Field(default=5.0, ge=1.0, le=60.0)


class TaskSettings(_Section):
    slots_io: int = Field(default=4, ge=1, le=16)
    slots_cpu_heavy: int = Field(default=1, ge=1, le=4)
    slots_llm: int = Field(default=1, ge=1, le=2)
    slots_browser: int = Field(default=1, ge=1, le=2)
    slots_elevated: int = Field(default=1, ge=1, le=1)
    cancel_grace_s: float = Field(default=3.0, ge=0.5, le=30.0)
    # Resource policy (Phase 15, FR-TSK-006): heavy background tasks wait below these
    policy_enabled: bool = True
    battery_min_percent: int = Field(default=20, ge=0, le=100)
    ram_min_gb: float = Field(default=1.5, ge=0.0, le=64.0)
    heavy_pair_min_gb: float = Field(default=3.0, ge=0.0, le=64.0)  # llm + cpu_heavy side by side
    # Notifications and history (FR-TSK-004/007)
    do_not_disturb: bool = False  # no Windows notifications; the Tasks page still lists everything
    retention_days: int = Field(default=90, ge=1, le=3650)

    def slots(self) -> dict[str, int]:
        return {
            "io": self.slots_io,
            "cpu_heavy": self.slots_cpu_heavy,
            "llm": self.slots_llm,
            "browser": self.slots_browser,
            "elevated": self.slots_elevated,
        }


class ExternalsSettings(_Section):
    """Optional explicit executable paths; empty string = auto-detect."""

    git: str = ""
    ollama: str = ""
    ffmpeg: str = ""


class ProfileSettings(_Section):
    """Model tag assigned to each profile ("" = none yet). Chosen in the Models page."""

    fast: str = ""
    balanced: str = ""
    quality: str = ""
    vision: str = ""
    embedding: str = ""


class ModelSettings(_Section):
    provider_url: str = "http://127.0.0.1:11434"
    # Start a private `ollama serve` when no server is running (never stops one we didn't start).
    manage_ollama: bool = True
    # Where a JARVIS-managed server stores models ("" = OLLAMA_MODELS env, else <models>/ollama).
    models_dir: str = ""
    keep_alive: str = "10m"  # unload after this much idle time (FR-BRN-009)
    num_thread: int = Field(default=4, ge=1, le=64)  # leave cores for the user (NFR-PERF-006)
    num_ctx: int = Field(default=4096, ge=1024, le=131_072)
    igpu: bool = False  # experimental: OLLAMA_IGPU_ENABLE for a JARVIS-managed server
    profiles: ProfileSettings = Field(default_factory=ProfileSettings)
    # Set once JARVIS has filled empty profiles from models already in Ollama (first run).
    # After that, a profile left at "none" stays that way.
    profiles_initialised: bool = False


class ChatSettings(_Section):
    default_profile: Literal["fast", "balanced", "quality"] = "balanced"
    temperature: float = Field(default=0.6, ge=0.0, le=1.5)
    max_answer_tokens: int = Field(default=1024, ge=64, le=8192)
    stream_batch_ms: int = Field(default=50, ge=10, le=500)  # token events at most every N ms
    auto_title: bool = True  # titles via the Fast profile (falls back to first words)
    max_attachment_mb: float = Field(default=1.0, gt=0, le=20)
    max_pdf_pages: int = Field(default=200, ge=1, le=2000)
    max_input_chars: int = Field(default=32_000, ge=1000, le=200_000)


class SecuritySettings(_Section):
    """Resource limits for tools (docs/12 §9), adjustable only within these hard bounds."""

    max_read_mb: float = Field(default=1.0, gt=0, le=20)  # largest file read into context
    max_batch_files: int = Field(default=500, ge=1, le=5000)
    max_output_kb: int = Field(default=64, ge=4, le=1024)  # tool output handed to the model
    default_timeout_s: float = Field(default=30.0, gt=0, le=600)
    locations_onboarded: bool = False  # first-run "authorised locations" dialog shown
    developer_tools: bool = False  # show the "Run tool" panel in Settings → Advanced


class BrowserSettings(_Section):
    """Browser automation (Phase 7, ADR-028)."""

    channel: Literal["chrome", "msedge"] = "chrome"  # installed browser; the other is fallback
    headless: bool = False  # visible by default (FR-WEB-008)
    idle_close_min: int = Field(default=10, ge=1, le=240)
    # Bing by default: DuckDuckGo's HTML endpoint answered automated Chrome with a bot check
    # (measured 2026-11-19); JARVIS never tries to get past such checks.
    search_engine: Literal["bing", "duckduckgo"] = "bing"
    search_min_interval_s: float = Field(default=2.0, ge=1.0, le=60.0)
    action_timeout_s: float = Field(default=30.0, ge=5.0, le=120.0)


class MemorySettings(_Section):
    """Personal memory (Phase 8). Everything stays in the local database."""

    enabled: bool = True  # use saved memories in chat answers
    prompt_budget_tokens: int = Field(default=400, ge=0, le=2000)
    suggest_from_chat: bool = True  # JARVIS may *suggest* memories; you accept or reject them
    db_warning_gb: float = Field(default=1.0, gt=0)


class VoiceSettings(_Section):
    """Voice (Phase 9). Off until the user turns it on; audio is never stored unless
    ``debug_recording`` is on (kept 24 h)."""

    enabled: bool = False
    input_device: str = ""  # device name; "" = Windows default
    output_device: str = ""
    language: Literal["en", "ta", "auto"] = "en"  # en → base.en; ta / auto → small (multilingual)
    push_to_talk_hotkey: str = "Ctrl+Alt+Space"
    mute_hotkey: str = "Ctrl+Alt+M"  # kill switch
    wake_word: bool = False  # "Hey Jarvis" (CC BY-NC-SA model: personal use)
    wake_threshold: float = Field(default=0.6, ge=0.1, le=0.99)
    continuous: bool = False  # listen for a follow-up after each spoken answer
    follow_up_s: float = Field(default=8.0, ge=2.0, le=30.0)
    barge_in: bool = False  # interrupt JARVIS by speaking (needs headphones: speakers echo)
    speak_replies: bool = True  # read answers to voice questions aloud
    auto_send: bool = True
    send_delay_s: float = Field(default=1.5, ge=0.0, le=10.0)
    silence_ms: int = Field(default=700, ge=300, le=3000)
    max_utterance_s: int = Field(default=30, ge=5, le=120)
    piper_voice: str = "en_GB-northern_english_male-medium"
    windows_voice: str = ""  # English fallback voice id/name ("" = first English voice)
    tamil_voice: str = ""  # "" = first Tamil (ta-IN) Windows voice, if installed
    speech_rate: float = Field(default=1.0, ge=0.5, le=2.0)
    volume: float = Field(default=1.0, ge=0.1, le=1.0)
    stt_threads: int = Field(default=4, ge=1, le=8)
    debug_recording: bool = False


class VisionSettings(_Section):
    """Screen and image understanding (Phase 10). Captures stay on this laptop and are deleted
    after ``capture_retention_min`` unless you save them."""

    # Windows that are never captured: blurred in full-screen captures, refused by name.
    excluded_processes: list[str] = Field(
        default_factory=lambda: [
            "keepass.exe", "keepassxc.exe", "bitwarden.exe", "1password.exe", "lastpass.exe",
            "dashlane.exe", "enpass.exe", "nordpass.exe", "proton pass.exe",
            "credentialuibroker.exe",
        ]
    )  # fmt: skip
    excluded_titles: list[str] = Field(
        default_factory=lambda: ["Windows Security", "KeePass", "Bitwarden", "1Password",
                                 "Credential Manager", "Net Banking", "Internet Banking"]
    )  # fmt: skip
    capture_retention_min: int = Field(default=60, ge=5, le=1440)
    max_image_px: int = Field(default=1024, ge=448, le=2048)  # long side sent to the vision model
    ocr_upscale_below_px: int = Field(default=1600, ge=0, le=4000)  # upscale ×2 if smaller
    vlm_timeout_s: int = Field(default=300, ge=30, le=1800)


class DevSettings(_Section):
    """Software development agent (Phase 11)."""

    model_profile: Literal["fast", "balanced", "quality"] = "balanced"  # who writes code
    max_fix_iterations: int = Field(default=3, ge=1, le=5)
    max_read_lines: int = Field(default=400, ge=50, le=2000)


class AgentSettings(_Section):
    """Multi-agent orchestration (Phase 14, ADR-037)."""

    router: Literal["keywords", "llm"] = "keywords"  # see docs/06 §0.7 (measured)
    planner: bool = True  # multi-agent requests become a plan card the user runs
    disabled: list[str] = Field(default_factory=list)  # agents turned off on the Agents page


class Settings(_Section):
    version: int = SETTINGS_VERSION
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    ui: UISettings = Field(default_factory=UISettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    runtime: RuntimeSettings = Field(default_factory=RuntimeSettings)
    tasks: TaskSettings = Field(default_factory=TaskSettings)
    externals: ExternalsSettings = Field(default_factory=ExternalsSettings)
    models: ModelSettings = Field(default_factory=ModelSettings)
    chat: ChatSettings = Field(default_factory=ChatSettings)
    security: SecuritySettings = Field(default_factory=SecuritySettings)
    browser: BrowserSettings = Field(default_factory=BrowserSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    vision: VisionSettings = Field(default_factory=VisionSettings)
    dev: DevSettings = Field(default_factory=DevSettings)
    agents: AgentSettings = Field(default_factory=AgentSettings)


Listener = Callable[[Settings, set[str]], None]


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _flat_keys(d: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            flat.update(_flat_keys(v, key + "."))
        else:
            flat[key] = v
    return flat


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(path)


class SettingsStore:
    """Thread-safe settings persistence with change notification."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._settings: Settings | None = None
        self._listeners: list[Listener] = []
        self.load_warning: str | None = None

    @property
    def current(self) -> Settings:
        with self._lock:
            return self._settings if self._settings is not None else self.load()

    def load(self) -> Settings:
        with self._lock:
            self.load_warning = None
            if not self.path.exists():
                settings = Settings()
                self._write(settings)
            else:
                try:
                    raw = tomllib.loads(self.path.read_text(encoding="utf-8"))
                    settings = Settings.model_validate(raw)
                except (
                    OSError,
                    UnicodeDecodeError,
                    tomllib.TOMLDecodeError,
                    ValidationError,
                ) as exc:
                    backup = self.path.with_name(
                        f"{self.path.name}.bak-{utc_now().strftime('%Y%m%dT%H%M%SZ')}"
                    )
                    try:
                        self.path.replace(backup)
                        where = f"moved to {backup.name}"
                    except OSError:
                        where = "could not be moved aside"
                    self.load_warning = (
                        f"Settings file was invalid ({type(exc).__name__}); {where}. "
                        "Default settings are in use."
                    )
                    log.warning(self.load_warning)
                    settings = Settings()
                    self._write(settings)
            self._settings = settings
            return settings

    def save(self, settings: Settings) -> None:
        with self._lock:
            validated = Settings.model_validate(settings.model_dump())
            old = self._settings
            self._write(validated)
            self._settings = validated
        self._notify(old, validated)

    def update(self, patch: dict[str, Any]) -> Settings:
        """Deep-merge ``patch`` into the current settings, validate, persist, notify."""
        with self._lock:
            merged = _deep_merge(self.current.model_dump(), patch)
            new = Settings.model_validate(merged)  # raises ValidationError on bad input
        self.save(new)
        return new

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def _write(self, settings: Settings) -> None:
        atomic_write_text(self.path, tomli_w.dumps(settings.model_dump(mode="json")))

    def _notify(self, old: Settings | None, new: Settings) -> None:
        before = _flat_keys(old.model_dump()) if old else {}
        after = _flat_keys(new.model_dump())
        changed = {k for k in after if before.get(k) != after[k]}
        if not changed:
            return
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(new, changed)
            except Exception:
                log.exception("settings listener failed")
