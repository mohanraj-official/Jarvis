"""System Monitor page (FR-UI-014). Samples psutil every 2 s on the core loop (off the GUI
thread) while the page is visible; nothing is polled when it is hidden."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import psutil
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout

from jarvis.ui import icons
from jarvis.ui.components.basic import Card, Label
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.context import UiContext
from jarvis.ui.pages.common import PageBase, human_bytes
from jarvis.ui.theme import tokens as t
from jarvis.ui.theme.manager import ThemeManager

REFRESH_MS = 2000


def sample_system(pid: int) -> dict[str, Any]:
    """Blocking psutil sampling — run via ``asyncio.to_thread``."""
    vm = psutil.virtual_memory()
    proc = psutil.Process(pid)
    with proc.oneshot():
        rss = proc.memory_info().rss
        threads = proc.num_threads()
        cpu_proc = proc.cpu_percent(None)
    children = proc.children(recursive=True)
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append(
            {"mount": part.mountpoint, "total": u.total, "free": u.free, "percent": u.percent}
        )
    battery = psutil.sensors_battery()
    return {
        "cpu_percent": psutil.cpu_percent(None),
        "per_cpu": psutil.cpu_percent(None, percpu=True),
        "ram_total": vm.total,
        "ram_used": vm.total - vm.available,
        "ram_available": vm.available,
        "ram_percent": vm.percent,
        "proc_rss": rss,
        "proc_threads": threads,
        "proc_cpu": cpu_proc / max(psutil.cpu_count() or 1, 1),
        "children": [{"pid": c.pid, "name": _safe_name(c)} for c in children],
        "disks": disks,
        "battery": None
        if battery is None
        else {
            "percent": battery.percent,
            "plugged": battery.power_plugged,
            "secs_left": battery.secsleft,
        },
        "ts": time.time(),
    }


def _safe_name(p: psutil.Process) -> str:
    try:
        return p.name()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return "?"


class _Metric(Card):
    def __init__(self, icon_name: str, title: str) -> None:
        super().__init__()
        head = QHBoxLayout()
        head.setSpacing(t.SPACE_2)
        self._icon = QLabel()
        self._icon_name = icon_name
        head.addWidget(self._icon)
        head.addWidget(Label(title, "caption"), 1)
        self.body.addLayout(head)
        self.value = Label("—", "metric")
        self.body.addWidget(self.value)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.body.addWidget(self.bar)
        self.detail = Label("", "muted")
        self.body.addWidget(self.detail)
        self.paint()

    def paint(self) -> None:
        self._icon.setPixmap(
            icons.pixmap(self._icon_name, ThemeManager.current_palette().text_secondary, 16)
        )

    def set(self, value: str, fraction: float | None, detail: str) -> None:
        self.value.setText(value)
        self.bar.setVisible(fraction is not None)
        if fraction is not None:
            self.bar.setValue(int(max(0.0, min(fraction, 1.0)) * 1000))
        self.detail.setText(detail)


class SystemMonitorPage(PageBase):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__(
            "System Monitor",
            "Live usage of this laptop and of JARVIS itself. Refreshes every 2 seconds.",
        )
        self.ctx = ctx
        grid = QGridLayout()
        grid.setHorizontalSpacing(t.SPACE_4)
        grid.setVerticalSpacing(t.SPACE_4)
        self.cpu = _Metric("cpu", "PROCESSOR")
        self.ram = _Metric("memory", "MEMORY")
        self.proc = _Metric("app", "JARVIS PROCESS")
        self.battery = _Metric("battery", "BATTERY")
        for i, m in enumerate((self.cpu, self.ram, self.proc, self.battery)):
            grid.addWidget(m, i // 2, i % 2)
        self.body.addLayout(grid)

        self.cores_card = Card()
        self.cores_card.body.addWidget(Label("PER-CORE LOAD", "caption"))
        self.cores_row = QHBoxLayout()
        self.cores_row.setSpacing(t.SPACE_2)
        self.cores_card.body.addLayout(self.cores_row)
        self._core_bars: list[QProgressBar] = []
        self.body.addWidget(self.cores_card)

        self.disks_card = Card()
        self.disks_card.body.addWidget(Label("DRIVES", "caption"))
        self.disks_layout = QVBoxLayout()
        self.disks_layout.setSpacing(t.SPACE_2)
        self.disks_card.body.addLayout(self.disks_layout)
        self._disk_rows: dict[str, tuple[Label, QProgressBar]] = {}
        self.body.addWidget(self.disks_card)

        # Phase 15 (FR-TSK-006): what the task policy sees and decides
        self.policy_card = Card()
        self.policy_card.body.addWidget(Label("BACKGROUND TASKS", "caption"))
        self.policy_status = Label("", "body")
        self.policy_status.setWordWrap(True)
        self.policy_card.body.addWidget(self.policy_status)
        self.policy_rules = Label("", "muted")
        self.policy_rules.setWordWrap(True)
        self.policy_card.body.addWidget(self.policy_rules)
        self.body.addWidget(self.policy_card)

        self.ext_card = Card()
        self.ext_card.body.addWidget(Label("EXTERNAL TOOLS", "caption"))
        self.ext_grid = QGridLayout()
        self.ext_grid.setHorizontalSpacing(t.SPACE_4)
        self.ext_card.body.addLayout(self.ext_grid)
        self.body.addWidget(self.ext_card)

        self.error = Label("", "error")
        self.error.hide()
        self.body.addWidget(self.error)

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self._inflight = False
        self.samples = 0
        ctx.theme.changed.connect(self._on_theme)
        self._load_externals()

    def _on_theme(self, _palette: object = None) -> None:
        for m in (self.cpu, self.ram, self.proc, self.battery):
            m.paint()

    def _load_externals(self) -> None:
        async def detect():
            return await self.ctx.services.externals.detect_all()

        def show(infos) -> None:
            for row, (name, info) in enumerate(infos.items()):
                self.ext_grid.addWidget(Label(name.capitalize()), row, 0)
                pill = StatusPill()
                if info.found:
                    pill.set_status(info.version or "found", "success", info.path or "")
                else:
                    pill.set_status("Not installed", "neutral", info.error or "")
                self.ext_grid.addWidget(pill, row, 1, Qt.AlignmentFlag.AlignLeft)
                when = {
                    "git": "Used by the dev agent (phase 11)",
                    "ollama": "Needed for the AI engine (phase 3)",
                    "ffmpeg": "Needed for audio/video (phase 13)",
                }.get(name, "")
                self.ext_grid.addWidget(Label(when, "muted"), row, 2)
            self.ext_grid.setColumnStretch(2, 1)

        self.ctx.bridge.call(detect(), show)

    def refresh(self) -> None:
        if self._inflight:
            return
        self._inflight = True

        def done(s: dict[str, Any]) -> None:
            self._inflight = False
            self.error.hide()
            self._show(s)

        def failed(err) -> None:
            self._inflight = False
            self.error.setText(f"Could not read system information: {err.message}")
            self.error.show()

        self.ctx.bridge.call(asyncio.to_thread(sample_system, os.getpid()), done, failed)

    def _show(self, s: dict[str, Any]) -> None:
        self.samples += 1
        self.cpu.set(
            f"{s['cpu_percent']:.0f}%", s["cpu_percent"] / 100, f"{len(s['per_cpu'])} logical cores"
        )
        self.ram.set(
            f"{human_bytes(s['ram_used'])} used",
            s["ram_percent"] / 100,
            f"{human_bytes(s['ram_available'])} available of {human_bytes(s['ram_total'])}",
        )
        kids = len(s["children"])
        plural = "es" if kids != 1 else ""
        self.proc.set(
            human_bytes(s["proc_rss"]),
            None,
            f"{s['proc_threads']} threads · CPU {s['proc_cpu']:.1f}% · "
            f"{kids} child process{plural}",
        )
        b = s["battery"]
        if b is None:
            self.battery.set("No battery", None, "")
        else:
            state = "Plugged in" if b["plugged"] else "On battery"
            self.battery.set(f"{b['percent']:.0f}%", b["percent"] / 100, state)
        while len(self._core_bars) < len(s["per_cpu"]):
            bar = QProgressBar()
            bar.setOrientation(Qt.Orientation.Vertical)
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setFixedHeight(48)
            bar.setStyleSheet(
                "QProgressBar { max-width: 10px; min-width: 10px; max-height: 48px; }"
            )
            self._core_bars.append(bar)
            self.cores_row.addWidget(bar)
        for bar, pct in zip(self._core_bars, s["per_cpu"], strict=False):
            bar.setValue(int(pct))
            bar.setToolTip(f"{pct:.0f}%")
        for d in s["disks"]:
            if d["mount"] not in self._disk_rows:
                lbl = Label("")
                bar = QProgressBar()
                bar.setRange(0, 1000)
                bar.setTextVisible(False)
                self.disks_layout.addWidget(lbl)
                self.disks_layout.addWidget(bar)
                self._disk_rows[d["mount"]] = (lbl, bar)
            lbl, bar = self._disk_rows[d["mount"]]
            lbl.setText(
                f"{d['mount']}  ·  {human_bytes(d['free'])} free of {human_bytes(d['total'])}"
            )
            bar.setValue(int(d["percent"] * 10))
        self._show_policy(s)

    def _show_policy(self, s: dict[str, Any]) -> None:
        cfg = self.ctx.settings.tasks
        tasks = self.ctx.services.tasks
        waiting = [x for x in tasks.list(active_only=True)
                   if x.status.value == "queued" and (x.progress_message or "").startswith("Waiting")]  # fmt: skip
        running = [
            x
            for x in tasks.list(active_only=True)
            if x.status.value == "running" and x.parent_id is None
        ]
        b = s["battery"]
        low_battery = b is not None and not b["plugged"] and b["percent"] < cfg.battery_min_percent
        low_ram = s["ram_available"] / 2**30 < cfg.ram_min_gb
        if not cfg.policy_enabled:
            status = "Resource policy is off: heavy tasks always start."
        elif low_battery or low_ram:
            why = ", ".join(x for x in (
                f"battery {b['percent']:.0f} % on battery" if low_battery else "",
                f"only {human_bytes(s['ram_available'])} free" if low_ram else "") if x)  # fmt: skip
            status = f"Heavy background tasks are held back ({why})."
        else:
            status = "Heavy background tasks may start."
        status += f" {len(running)} running · {len(waiting)} waiting for resources."
        self.policy_status.setText(status)
        self.policy_rules.setText(
            f"Rules: AI-model and heavy tasks you did not start interactively wait while unplugged "
            f"below {cfg.battery_min_percent} % or with less than {cfg.ram_min_gb:g} GB free, and run "
            f"side by side only with {cfg.heavy_pair_min_gb:g} GB free. A waiting task can be started "
            "anyway from the Tasks page. Chat answers are never held back."
        )

    def on_shown(self) -> None:
        self.refresh()
        self._timer.start()

    def on_hidden(self) -> None:
        self._timer.stop()
