"""Resource policy (FR-TSK-006, docs/14 §3): heavy background work waits while the laptop is on
battery below a threshold or memory is short; ``llm`` and ``cpu_heavy`` tasks only run side by
side when there is memory for both.

Interactive work (priority ≥ 80, e.g. a chat answer you are waiting for) is never held back: the
model manager already refuses to load a model that does not fit. A waiting task can be started
anyway from the Tasks page (per-task override).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import psutil

INTERACTIVE_PRIORITY = 80
HEAVY = ("llm", "cpu_heavy")


@dataclass(frozen=True)
class Resources:
    battery_percent: float | None  # None: no battery (desktop) or unknown
    plugged: bool | None
    ram_available_gb: float
    ram_total_gb: float


@dataclass(frozen=True)
class PolicySettings:
    enabled: bool = True
    battery_min_percent: int = 20
    ram_min_gb: float = 1.5
    heavy_pair_min_gb: float = 3.0


def read_resources() -> Resources:
    vm = psutil.virtual_memory()
    try:
        bat = psutil.sensors_battery()
    except (AttributeError, NotImplementedError, OSError, RuntimeError):
        bat = None
    return Resources(
        battery_percent=float(bat.percent) if bat is not None else None,
        plugged=bool(bat.power_plugged)
        if bat is not None and bat.power_plugged is not None
        else None,
        ram_available_gb=vm.available / 2**30,
        ram_total_gb=vm.total / 2**30,
    )


class ResourcePolicy:
    def __init__(self, settings: Callable[[], PolicySettings] | None = None,
                 read: Callable[[], Resources] = read_resources) -> None:  # fmt: skip
        self.settings = settings or PolicySettings
        self.read = read
        self.last: Resources | None = None

    def snapshot(self) -> Resources:
        self.last = self.read()
        return self.last

    def check(
        self, resource_class: str, priority: int, running: set[str] | frozenset[str] = frozenset()
    ) -> str | None:
        """Why a task of this class may not start now (shown to the user), or None."""
        s = self.settings()
        if not s.enabled or resource_class not in HEAVY or priority >= INTERACTIVE_PRIORITY:
            return None
        r = self.snapshot()
        if (
            r.battery_percent is not None
            and r.plugged is False
            and r.battery_percent < s.battery_min_percent
        ):
            return f"Waiting: battery at {r.battery_percent:.0f} % and unplugged (needs {s.battery_min_percent} %)"
        if r.ram_available_gb < s.ram_min_gb:
            return (
                f"Waiting: {r.ram_available_gb:.1f} GB of memory free (needs {s.ram_min_gb:g} GB)"
            )
        other = "cpu_heavy" if resource_class == "llm" else "llm"
        if other in running and r.ram_available_gb < s.heavy_pair_min_gb:
            what = "the AI model" if other == "llm" else "another heavy task"
            return (
                f"Waiting: {what} is running and only {r.ram_available_gb:.1f} GB of memory is free"
            )
        return None

    def status_text(self) -> str:
        """One line for the System Monitor page."""
        s = self.settings()
        r = self.last or self.snapshot()
        if not s.enabled:
            return "Resource policy is off: heavy tasks always start."
        problems = []
        if (
            r.battery_percent is not None
            and r.plugged is False
            and r.battery_percent < s.battery_min_percent
        ):
            problems.append(f"battery {r.battery_percent:.0f} % unplugged")
        if r.ram_available_gb < s.ram_min_gb:
            problems.append(f"{r.ram_available_gb:.1f} GB free")
        if problems:
            return "Heavy background tasks are waiting (" + ", ".join(problems) + ")."
        return "Heavy background tasks may start."
