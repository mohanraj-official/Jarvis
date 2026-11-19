"""Page registry (FR-UI-008): a page is shown only when its capability is usable."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtWidgets import QWidget

from jarvis.core.capabilities import CapabilityRegistry
from jarvis.ui.context import UiContext


@dataclass(frozen=True)
class PageSpec:
    id: str
    title: str
    icon: str
    group: str
    factory: Callable[[UiContext], QWidget]
    capability: str = "desktop_ui"
    shortcut: str | None = None


class PageRegistry:
    def __init__(self) -> None:
        self._pages: list[PageSpec] = []

    def register(self, spec: PageSpec) -> None:
        if any(p.id == spec.id for p in self._pages):
            raise ValueError(f"duplicate page id {spec.id}")
        self._pages.append(spec)

    def visible(self, capabilities: CapabilityRegistry) -> list[PageSpec]:
        out = []
        for spec in self._pages:
            cap = capabilities.get(spec.capability)
            if cap is not None and cap.usable:
                out.append(spec)
        return out

    def all(self) -> list[PageSpec]:
        return list(self._pages)
