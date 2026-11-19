"""Truthful feature-availability registry (docs/08 §5, FR-UI-008).

The UI shows a page or control only when its capability is ``available`` or
``experimental``; other statuses render an honest explanation.
"""

from __future__ import annotations

import threading
from enum import StrEnum

from pydantic import BaseModel

from jarvis.core.events import EventBus


class CapabilityStatus(StrEnum):
    AVAILABLE = "available"
    EXPERIMENTAL = "experimental"
    NOT_INSTALLED = "not_installed"
    UNAVAILABLE_HARDWARE = "unavailable_hardware"
    PLANNED = "planned"
    ERROR = "error"


class Capability(BaseModel):
    id: str
    title: str
    status: CapabilityStatus
    detail: str = ""
    phase: int | None = None

    @property
    def usable(self) -> bool:
        return self.status in (CapabilityStatus.AVAILABLE, CapabilityStatus.EXPERIMENTAL)


# Initial truth at the end of Phase 1. Each phase flips its own entries when — and only
# when — the feature is implemented and its probe succeeds.
_DEFAULTS: tuple[tuple[str, str, int], ...] = (
    ("desktop_ui", "Desktop application", 2),
    ("llm", "Local AI model engine", 3),
    ("chat", "Chat", 4),
    ("tools", "Permissions and tool engine", 5),
    ("system_agent", "Windows system agent", 6),
    ("browser", "Browser automation", 7),
    ("memory", "Personal memory", 8),
    ("voice", "Voice assistant", 9),
    ("vision", "Screen and vision", 10),
    ("dev_agent", "Software development agent", 11),
    ("image", "Image processing", 12),
    ("media", "Audio and video processing", 13),
    ("agents", "Multi-agent orchestration", 14),
)


class CapabilityRegistry:
    def __init__(self, bus: EventBus | None = None, *, seed_defaults: bool = True) -> None:
        self._bus = bus
        self._lock = threading.Lock()
        self._caps: dict[str, Capability] = {}
        if seed_defaults:
            for cap_id, title, phase in _DEFAULTS:
                self._caps[cap_id] = Capability(
                    id=cap_id,
                    title=title,
                    status=CapabilityStatus.PLANNED,
                    detail=f"Planned for phase {phase}.",
                    phase=phase,
                )
            self._caps["video_generation"] = Capability(
                id="video_generation",
                title="Video generation",
                status=CapabilityStatus.UNAVAILABLE_HARDWARE,
                detail="Needs a high-memory dedicated GPU; this laptop has integrated graphics.",
            )
            self._caps["music_generation"] = Capability(
                id="music_generation",
                title="Music generation",
                status=CapabilityStatus.UNAVAILABLE_HARDWARE,
                detail="Local music models run far slower than real time on this CPU.",
            )

    def set(
        self,
        cap_id: str,
        status: CapabilityStatus,
        detail: str = "",
        *,
        title: str | None = None,
        phase: int | None = None,
    ) -> Capability:
        with self._lock:
            old = self._caps.get(cap_id)
            cap = Capability(
                id=cap_id,
                title=title or (old.title if old else cap_id),
                status=status,
                detail=detail,
                phase=phase if phase is not None else (old.phase if old else None),
            )
            self._caps[cap_id] = cap
            changed = old is None or old.status != cap.status or old.detail != cap.detail
        if changed and self._bus is not None:
            self._bus.publish("capability.changed", cap)
        return cap

    def get(self, cap_id: str) -> Capability | None:
        with self._lock:
            return self._caps.get(cap_id)

    def all(self) -> list[Capability]:
        with self._lock:
            return sorted(self._caps.values(), key=lambda c: (c.phase or 99, c.id))
